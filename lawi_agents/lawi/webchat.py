"""Web chat (POST /api/chat and the website's /api/web-chat): a small LangGraph that runs
safety gate -> persona router -> flight sub-agent | knowledge-base answer | human handoff.

Grounding rule: every factual sentence comes from a knowledge base row (destinations, faq, visa_and_entry,
seasonal_tips) or from FlightLogisticsAgent. If nothing matches, the bot says so and offers a human.
The graph is stateless per call. The only session facts kept server side are the persona and the
'a designer has this chat' flag, held in the service store under an opaque session hash."""
import re
from typing import TypedDict, Optional

from langgraph.graph import StateGraph, START, END

from .flight import detect_flight_intent, detect_passport, FlightLogisticsAgent
from .intents import detect_booking_intent
from .personas import PERSONAS, detect_persona, persona_key
from .safety import check_prompt_safety

STOP_WORDS = set('the a an and or of to in on for with from is are was were be do does did can could would should i we you my our your me us it this that '
                 'what when where which who how why about any some there their they them have has had will just like want need get tell please hi hello '
                 'best good time visit trip travel go going plan planning'.split())
INTERNAL_COLUMNS = {'commission_note', 'contact', 'partner', 'booking_link'}     # never shown publicly


class WebState(TypedDict, total=False):
    message: str
    persona: str
    market: str
    human_active: bool
    blocked: str
    flight_intent: bool
    booking_intent: bool
    replies: list
    handoff: bool


def public_row(row):
    return {k: v for k, v in row.items() if k not in INTERNAL_COLUMNS}


def keywords(text):
    return [w for w in re.findall(r'[a-z]{4,}', (text or '').lower()) if w not in STOP_WORDS][:8]


def _date(v): return (v or '')[:10]


def kb_answer(db, text):
    """Returns (reply_text or None). Looks only at stored, verified rows."""
    words = keywords(text)
    if not words: return None
    scored = {}
    for w in words:
        for r in db.kb_list('faq', q=w, limit=5):
            scored[('faq', r['id'])] = (scored.get(('faq', r['id']), (0, r))[0] + 1, r)
        for r in db.kb_list('destinations', q=w, limit=5):
            scored[('dest', r['id'])] = (scored.get(('dest', r['id']), (0, r))[0] + 1, r)
    if not scored: return None
    (kind, _), (_, row) = max(scored.items(), key=lambda kv: kv[1][0])
    if kind == 'faq':
        tail = f" (verified {_date(row.get('last_verified'))})" if row.get('last_verified') else ''
        return row['approved_answer'] + tail
    bits = [f"{row['name']} ({row['country']})."]
    if row.get('highlights'): bits.append('Highlights: ' + row['highlights'].rstrip('.') + '.')
    if row.get('best_months'): bits.append('Best months: ' + row['best_months'] + '.')
    if row.get('avoid_months'): bits.append('Months to avoid or expect rain: ' + row['avoid_months'] + '.')
    if row.get('getting_there'): bits.append('Getting there: ' + row['getting_there'].rstrip('.') + '.')
    if row.get('typical_trip_length'): bits.append('Typical trip length: ' + row['typical_trip_length'] + '.')
    if row.get('last_verified'): bits.append(f"Last verified {_date(row['last_verified'])}.")
    return ' '.join(bits)


def build_web_graph(db, flight: FlightLogisticsAgent):
    def safety(state: WebState):
        s = check_prompt_safety(state['message'])
        if s.ok: return {}
        return {'blocked': s.category, 'replies': [{'text': s.reply}]}

    def router(state: WebState):
        t = state['message']
        return {'persona': detect_persona(t, state.get('persona'), state.get('market')),
                'flight_intent': detect_flight_intent(t), 'booking_intent': detect_booking_intent(t)}

    def flight_node(state: WebState):
        r = flight.respond(state['message'], detect_passport(state['message']))
        reply = {'text': r.text}
        if r.needs_human_review: reply['whatsapp_text'] = 'Hi Lawi, I have a question about transit visas for my flights.'
        return {'replies': [reply]}

    def handoff_node(state: WebState):
        return {'handoff': True, 'replies': [{
            'text': ("A Lawi designer prepares official quotes and bookings. Please continue on WhatsApp so they can reach you, "
                     "or leave your details in the contact form on this page."),
            'options': ['Continue on WhatsApp'], 'whatsapp_text': 'Hi Lawi, I would like an official quote for my trip.'}]}

    def kb_node(state: WebState):
        ans = kb_answer(db, state['message'])
        if ans: return {'replies': [{'text': ans}]}
        p = PERSONAS[state['persona']]
        return {'replies': [{'text': (f"I don't have verified details on that yet, and I won't guess. A Lawi designer can answer it. "
                                      f"I'm {p['name']}: ask me about {', '.join(p['countries'])} or tell me about your trip."),
                             'options': ['Talk to a designer'], 'whatsapp_text': 'Hi Lawi, I have a question about my trip.'}]}

    g = StateGraph(WebState)
    for n, f in (('safety', safety), ('router', router), ('flight', flight_node), ('handoff', handoff_node), ('kb', kb_node)):
        g.add_node(n, f)
    g.add_edge(START, 'safety')
    g.add_conditional_edges('safety', lambda s: END if s.get('blocked') else 'router', {END: END, 'router': 'router'})
    g.add_conditional_edges('router', lambda s: 'handoff' if s['booking_intent'] else ('flight' if s['flight_intent'] else 'kb'),
                            {'handoff': 'handoff', 'flight': 'flight', 'kb': 'kb'})
    for n in ('flight', 'handoff', 'kb'): g.add_edge(n, END)
    return g.compile()
