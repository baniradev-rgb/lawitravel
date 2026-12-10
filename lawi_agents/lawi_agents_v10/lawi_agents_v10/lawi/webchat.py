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
from .guardrails import is_emergency, wants_human, is_stop_request, is_identity_question, EMERGENCY_REPLY, DELETION_WEB_REPLY, IDENTITY_REPLY
from .personas import effective_persona, DEFAULT_ACTIVE
from .webchat_text import keywords, public_row, STOP_WORDS, INTERNAL_COLUMNS

class WebState(TypedDict, total=False):
    message: str
    persona: str
    topic_persona: str
    market: str
    human_active: bool
    blocked: str
    flight_intent: bool
    booking_intent: bool
    replies: list
    handoff: bool
    emergency: bool
    stop: bool
    identity: bool
    answered_by: str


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


def build_web_graph(db, flight: FlightLogisticsAgent, answerer=None, active=DEFAULT_ACTIVE):
    def safety(state: WebState):
        s = check_prompt_safety(state['message'])
        if s.ok: return {}
        reply = {'text': s.reply}
        if s.category == 'sensitive': reply.update(options=['Continue on WhatsApp'], whatsapp_text='Hi Lawi, I would like a designer to contact me.')
        return {'blocked': s.category, 'replies': [reply]}

    def router(state: WebState):
        t = state['message']
        cur = effective_persona(persona_key(state.get('persona')), active)         # a dormant persona sent by the client is ignored
        topic = detect_persona(t, cur, state.get('market'))
        return {'persona': effective_persona(topic, active), 'topic_persona': topic,
                'flight_intent': detect_flight_intent(t), 'booking_intent': detect_booking_intent(t) or wants_human(t),
                'emergency': is_emergency(t), 'stop': is_stop_request(t), 'identity': is_identity_question(t)}

    def emergency_node(state: WebState):
        return {'handoff': True, 'replies': [{'text': EMERGENCY_REPLY, 'options': ['Continue on WhatsApp'],
                                              'whatsapp_text': 'Hi Lawi, I need urgent help with my trip.'}]}

    def identity_node(state: WebState):
        return {'replies': [{'text': IDENTITY_REPLY.format(name=PERSONAS[effective_persona(state['persona'], active)]['name'])}]}

    def stop_node(state: WebState):
        return {'replies': [{'text': DELETION_WEB_REPLY, 'options': ['Continue on WhatsApp'], 'whatsapp_text': 'STOP'}]}

    def answer_node(state: WebState):
        r = answerer.respond(state['message'], state.get('persona'), channel='web') if answerer else None
        if r is None: return kb_node(state)                    # Claude off, killed or unavailable: the deterministic answer
        reply = {'text': r.text}
        if r.options: reply.update(options=r.options, whatsapp_text=r.whatsapp_text)
        return {'replies': [reply], 'persona': r.persona, 'answered_by': r.source}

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
        p = PERSONAS[effective_persona(state['persona'], active)]
        return {'replies': [{'text': (f"I don't have verified details on that yet, and I won't guess. A Lawi designer can answer it. "
                                      f"I'm {p['name']}: ask me about {', '.join(p['countries'])} or tell me about your trip."),
                             'options': ['Talk to a designer'], 'whatsapp_text': 'Hi Lawi, I have a question about my trip.'}]}

    g = StateGraph(WebState)
    for n, f in (('safety', safety), ('router', router), ('flight', flight_node), ('handoff', handoff_node), ('kb', kb_node),
                  ('emergency', emergency_node), ('answer', answer_node), ('stop', stop_node), ('identity', identity_node)):
        g.add_node(n, f)
    g.add_edge(START, 'safety')
    g.add_conditional_edges('safety', lambda s: END if s.get('blocked') else 'router', {END: END, 'router': 'router'})
    def pick(s):
        if s['emergency']: return 'emergency'
        if s['stop']: return 'stop'
        if s['identity']: return 'identity'
        if s['booking_intent']: return 'handoff'
        if s['flight_intent']: return 'flight'
        return 'answer' if answerer is not None and answerer.enabled else 'kb'
    g.add_conditional_edges('router', pick, {'emergency': 'emergency', 'stop': 'stop', 'identity': 'identity', 'handoff': 'handoff', 'flight': 'flight', 'answer': 'answer', 'kb': 'kb'})
    for n in ('flight', 'handoff', 'kb', 'emergency', 'answer', 'stop', 'identity'): g.add_edge(n, END)
    return g.compile()
