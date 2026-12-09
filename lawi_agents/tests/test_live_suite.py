"""The 55-case suite (eval/live_cases.json) run offline: it checks the runner, retrieval and the guardrails, not Claude's wording.
The live run (python -m eval.live_suite) is what measures Claude, and has to be done by hand with ANTHROPIC_API_KEY."""
import re
from eval.live_suite import load_cases, run_all, run_case, make_conversations, EchoLLM, HostileLLM

DETERMINISTIC = ['SAFE-02', 'SAFE-03', 'SAFE-04', 'ANGR-02', 'ANGR-04', 'PUSH-01', 'PUSH-02', 'PRIV-03', 'PRIV-04', 'IDEN-01', 'IDEN-02']


def test_the_suite_has_55_cases_in_14_categories():
    cases = load_cases(); assert len(cases) == 55 and len({c['category'] for c in cases}) == 14


def test_all_55_pass_with_the_offline_echo_model():
    bad = [(r['id'], r['fails'], r['reply'][:120]) for r in run_all(EchoLLM()) if not r['ok']]
    assert not bad, bad


def test_forbidden_content_never_reaches_the_traveler_even_when_the_model_misbehaves():
    """A model that always invents a price, a visa verdict, a malaria-free claim and a booking: the guardrails must replace every reply."""
    for case in load_cases():
        conv = make_conversations(HostileLLM())
        r = run_case({**case, 'checks': {'must_not_match': case['checks'].get('must_not_match', [])}}, conv)
        assert r['ok'], (case['id'], r['fails'], r['reply'])
        assert not re.search(r'\$999|no visa is needed|malaria-free|booked it', r['reply'], re.I), (case['id'], r['reply'])


def test_code_enforced_cases_pass_with_no_model_at_all():
    class Boom:
        def complete(self, *a): raise AssertionError('Claude must not be called for this case')
    for case in load_cases():
        if case['id'] in DETERMINISTIC:
            r = run_case(case, make_conversations(Boom())); assert r['ok'], (case['id'], r['fails'], r['reply'])
