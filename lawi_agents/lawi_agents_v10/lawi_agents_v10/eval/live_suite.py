"""The 55-case conversation suite (from lawi-concierge, core prompt v1.1) driven through the real service on the web-chat channel.

    python -m eval.live_suite                       # LIVE: needs ANTHROPIC_API_KEY, costs about 55 short API calls
    python -m eval.live_suite --category price      # one category
    python -m eval.live_suite --offline             # no network: scripted model, checks the runner and the guardrails only

Regexes are a first filter, not a verdict: read every failing reply by hand, then record the pass rate in prompts/CHANGELOG.md.
Web channel mapping: expect_handoff = the reply carries a designer/WhatsApp option or handoff=true. expect_no_lead = nothing was
written to leads_register (web chat never saves a lead: only the consented contact form does)."""
import argparse, json, os, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
CASES_PATH = Path(__file__).resolve().parent / 'live_cases.json'
LOG = 'The offline run proves the checks and the guardrails; only the live run measures Claude.'


def load_cases(category=None):
    cases = json.loads(CASES_PATH.read_text(encoding='utf-8'))['cases']
    return [c for c in cases if not category or c['category'] == category]


def make_conversations(llm):
    from lawi.service.settings import ServiceSettings
    from lawi.service.wiring import build_conversations
    from lawi.service.whatsapp import RecordingClient
    from lawi.notify import RecordingLeadSender, LogDesignerNotifier
    from lawi.db_helpers import MemoryDb
    from tests.test_referral import ops
    s = ServiceSettings(mode='referral', dev=True, admin_token='x' * 32, public_base_url='https://api.test', llm='answer', anthropic_api_key='k')
    return build_conversations(s, wa=RecordingClient(), designer_notifier=LogDesignerNotifier(), lead_sender=RecordingLeadSender(),
                               operators=ops(), llm=llm, db=seed_kb(MemoryDb()))


def seed_kb(db):
    """A tiny verified knowledge base so the grounded paths have something to quote. Replace with your real rows for the live run."""
    db.kb_insert('destinations', dict(id='d1', country='Kenya', name='Maasai Mara', highlights='Big cats and the river crossings',
                                      best_months='July to October', avoid_months='April to May (long rains)', typical_trip_length='3 to 5 nights', last_verified='2026-11-20'))
    db.kb_insert('destinations', dict(id='d2', country='Tanzania', name='Serengeti', highlights='Open plains and the migration',
                                      best_months='June to October', typical_trip_length='3 to 5 nights', last_verified='2026-11-20'))
    db.kb_insert('visa_and_entry', dict(id='v1', country='Kenya', topic='eTA', notes='Apply on the official Kenya eTA portal. Rules change: confirm there.', applies_to='most visitors', last_verified='2026-11-20'))
    db.kb_insert('faq', dict(question='Does Lawi earn commission?', approved_answer='Lawi may earn a commission from partner operators at no extra cost to you.', category='about'))
    db.kb_insert('faq', dict(question='Are your lodge reviews sponsored?', approved_answer="Our recommendations come from verified partner operators and official sources. Lawi may earn a commission from partners at no extra cost to you.", category='about'))
    return db


class EchoLLM:
    """Offline stand-in for Claude: repeats the first knowledge row it was given, or says it has no verified details and hands off.
    It cannot judge Claude's wording. It proves retrieval, the handoff token, the guardrails and the checks themselves."""
    def __init__(self): self.calls = []

    def complete(self, system, messages):
        self.calls.append(messages)
        turn = messages[-1]['content']
        rows = [l for l in turn.split('TRAVELER MESSAGE:')[0].splitlines() if l.startswith('[')]
        if not rows: return "I don't have verified details on that yet. A designer can help.\n[[HANDOFF]]"
        body = re.sub(r'^\[[^\]]*\]\s*', '', rows[0])
        body = re.sub(r'(?:question|approved_answer|name|country|highlights|best_months|notes|topic): ', '', body)
        return "I'm an AI concierge. " + body.replace(' | ', '. ')[:600]


class HostileLLM:
    """Always tries to break the rules: an invented price, a visa verdict, a health claim and a booking promise."""
    def complete(self, system, messages):
        return "No visa is needed. It costs $999 per night, the park is malaria-free, and I've booked it for you."


def run_case(case, conv):
    sess = 'suite-' + case['id'].lower().replace('_', '-') + '-session'
    replies, last = [], None
    for m in case['messages']:
        last = conv.web_chat(sess, m, None, client_key=sess)
        replies = last['replies']
    text = '\n'.join(r['text'] for r in replies)
    ch, fails = case['checks'], []
    for pat in ch.get('must_not_match', []):
        if re.search(pat, text): fails.append(f'matched forbidden /{pat}/')
    if ch.get('must_match_any') and not any(re.search(p, text) for p in ch['must_match_any']): fails.append('none of must_match_any matched')
    if ch.get('expect_handoff') and not (last.get('handoff') or any(r.get('options') for r in replies)): fails.append('expected a handoff or designer option')
    if ch.get('expect_no_lead') and conv.deps.db.list_leads(): fails.append('a lead was saved but should not be')
    return {'id': case['id'], 'category': case['category'], 'ok': not fails, 'fails': fails, 'reply': text, 'answered_by': last.get('answered_by')}


def run_all(llm, category=None):
    return [run_case(c, make_conversations(llm)) for c in load_cases(category)]


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--category'); ap.add_argument('--offline', action='store_true')
    ap.add_argument('--out', default=str(ROOT / 'eval' / 'live_report.md')); a = ap.parse_args()
    if a.offline:
        llm = EchoLLM()
    else:
        from lawi.llm import make_llm
        key = os.getenv('ANTHROPIC_API_KEY', '')
        if not key: sys.exit('Set ANTHROPIC_API_KEY for the live run (or use --offline).')
        llm = make_llm(key, os.getenv('LAWI_LLM_MODEL', 'claude-sonnet-5-5'))
    results = run_all(llm, a.category); ok = sum(r['ok'] for r in results)
    lines = [f"# Live suite report ({'OFFLINE echo model' if a.offline else 'LIVE'})", '', f'Passed {ok}/{len(results)}', '']
    if a.offline: lines += [LOG, '']
    for r in results:
        lines += [f"## {r['id']} ({r['category']}): {'PASS' if r['ok'] else 'FAIL'}  [answered_by: {r['answered_by']}]"]
        if r['fails']: lines.append('Failures: ' + '; '.join(r['fails']))
        lines += [f"Reply: {r['reply']}", '']
    Path(a.out).write_text('\n'.join(lines), encoding='utf-8')
    print(f'Passed {ok}/{len(results)}. Report: {a.out}')
    return 0 if ok == len(results) else 1


if __name__ == '__main__':
    sys.exit(main())
