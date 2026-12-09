"""LangGraph assembly: supervisor + six agents, designer review as an interrupt, and the
deterministic booking subgraph. The supervisor's routing is rule-based (the Part 5 rules),
with hard gates the model could never override. Agent 'brains' here are deterministic
policies; swap any node for an LLM agent (create_react_agent) with the Part 5 prompt and
the same tools, and keep the gates and the validator exactly as they are."""
import os
from dataclasses import dataclass, field
from datetime import date, datetime
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import StateGraph, START, END
from langgraph.types import Command, interrupt
from langgraph.checkpoint.memory import MemorySaver

from . import config as C
from .state import LawiState, MARKET_PERSONA
from .schemas import missing_fields
from .flags import BLOCKING
from .util import brief_sig
from .security import redact_pii
from .intake import IntakeFlow, is_yes, is_no
from .research import run_research
from .planner import plan
from .pricing import build_quote, public_view, indicative_range
from .referral import (SHARED, estimate_message, check_referral_gates, lead_id_for, build_lead)
from .operators import default_registry
from .notify import RecordingLeadSender
from .booking import BookingWorkflow, GateError, booking_message
from .concierge import (FlightStatusMock, scan_disruptions, propose_rebooking_options,
                        handle_traveler_message, pretrip_pack, shorten)
from .mock.supplier import SupplierMock
from .mock.payments import PaymentSandbox
from .kb import KnowledgeBase
from .flight import FlightLogisticsAgent, detect_flight_intent, parse_flight_query, detect_passport
from .personas import detect_persona, effective_persona, DEFAULT_ACTIVE
from .db_helpers import MemoryDb
from .tools.crm import CRM, detect_currency


@dataclass
class Deps:
    supplier: SupplierMock = field(default_factory=SupplierMock)
    payments: PaymentSandbox = field(default_factory=PaymentSandbox)
    kb: KnowledgeBase = field(default_factory=KnowledgeBase)
    crm: CRM = field(default_factory=CRM)
    flight_status: FlightStatusMock = field(default_factory=FlightStatusMock)
    flow: IntakeFlow = field(default_factory=IntakeFlow)
    ratesheets: tuple = ()
    today: date = date(2026, 12, 2)
    now: datetime = datetime(2026, 12, 2, 9, 0)
    workflow: BookingWorkflow = None
    mode: str = 'referral'      # 'referral' (default, matches the website) or 'full' (holds and payments)
    operators: object = None
    lead_sender: object = None
    db: object = None           # knowledge base, leads register and handoffs log (MemoryDb or PgDb)
    flight: object = None       # FlightLogisticsAgent
    answerer: object = None     # lawi.answer.Answerer (Claude answer node); None or disabled = the deterministic flow

    def __post_init__(self):
        if self.mode not in ('referral', 'full'):
            raise ValueError("mode must be 'referral' or 'full'")
        if self.workflow is None:
            self.workflow = BookingWorkflow(self.supplier, self.payments, enabled=(self.mode == 'full'))
        if self.operators is None:
            self.operators = default_registry()
        if self.lead_sender is None:
            self.lead_sender = RecordingLeadSender()
        if self.db is None:
            self.db = MemoryDb()
        if self.flight is None:
            self.flight = FlightLogisticsAgent(airlines=lambda: self.db.kb_list('airlines', limit=50), marker=os.getenv('TRAVELPAYOUTS_MARKER', ''))


def last_human(state):
    for m in reversed(state.get('messages', [])):
        if getattr(m, 'type', '') == 'human':
            return m
    return None


def merge_flags(state, new):
    out = list(state.get('flags', []))
    for f in new:
        if f not in out: out.append(f)
    return out


# ---------------------------------------------------------------- supervisor routing
def route(state, deps):
    """The ten Part 5 routing rules. Returns (next_agent, reason)."""
    flags = set(state.get('flags', []))
    if flags & BLOCKING:
        return 'human', f'blocking flags: {sorted(flags & BLOCKING)}'
    booking, referral = state.get('booking') or {}, state.get('referral') or {}
    if booking.get('status') == 'confirmed' or referral.get('status') == 'referred':
        if state.get('awaiting_user'): return 'end', 'waiting for traveler'
        return 'concierge', 'trip booked' if booking.get('status') == 'confirmed' else 'traveler referred to an operator'
    if state.get('awaiting_user'):
        return 'end', 'waiting for traveler'
    brief, intake = state.get('trip_brief', {}), state.get('intake') or {}
    if intake.get('cursor') != 'done' or missing_fields(brief):
        return 'intake', 'brief incomplete'
    sig = brief_sig(brief)
    research = state.get('research')
    if not research or research.get('brief_sig') != sig:
        return 'research', 'research missing or brief changed'
    it = state.get('itinerary')
    if not it or it.get('brief_sig') != sig:
        return 'planner', 'itinerary missing or brief changed'
    q = state.get('quote')
    if (not q or q.get('itinerary_id') != it['id'] or q.get('brief_sig') != sig
            or date.fromisoformat(q['expires_at']) < deps.today):
        return 'pricing', 'quote missing, stale or expired'
    if q['status'] == 'needs_review':
        if 'over_budget' in q['internal']['reasons'] and state.get('replans', 0) < 1:
            return 'planner', 'over budget: replan with the value tier'
        return 'human', 'quote needs designer review'
    ap = state.get('approval') or {}
    if not ap.get('designer_approved') or ap.get('quote_id') != q['id']:
        return 'human', 'designer review required'
    if not ap.get('traveler_confirmed'):
        return 'intake', 'traveler confirmation required'
    return ('referral' if deps.mode == 'referral' else 'booking'), 'all gates passed'


def make_supervisor(deps):
    def supervisor(state: LawiState):
        target, reason = route(state, deps)
        audit = list(state.get('audit', []))
        tail = []
        for a in reversed(audit):               # entries since the last wait for the traveler
            if a['next'] == 'end': break
            tail.append(a['next'])
        update = {'next_agent': target}
        if target not in ('end', 'human') and len(tail) >= C.MAX_REPEATS and set(tail[:C.MAX_REPEATS]) == {target}:
            target, reason = 'human', 'loop detected: same agent repeated without new information'
            update.update(next_agent='human', flags=merge_flags(state, ['loop_detected']))
        update['audit'] = audit + [{'next': target, 'reason': reason}]
        return Command(goto=END if target == 'end' else target, update=update)
    return supervisor


# ---------------------------------------------------------------- app-v8: persona router and flight sub-agent
def should_route_to_flight_agent(state):
    """Conditional edge after the router: flight intent hands control to FlightLogisticsAgent."""
    return 'flight_agent' if state.get('flight_intent_detected') else 'supervisor'


def make_route_after_router(deps):
    """Flight intent -> flight agent. A traveler QUESTION -> the Claude answer node when it is enabled (LAWI_LLM, kill switch).
    Everything else -> supervisor, exactly as before."""
    def route_after_router(state):
        if state.get('flight_intent_detected'): return 'flight_agent'
        lh = last_human(state); text = lh.content if lh else ''
        a = deps.answerer
        if a is not None and a.should_answer(text) and not (state.get('approval') or {}).get('confirmation_requested'): return 'answer'
        return 'supervisor'
    return route_after_router


def make_answer(deps):
    """answer node: Claude answers the question from knowledge-base rows, then the pending intake question is asked again.
    Falls back to the supervisor (the old flow) if Claude is unavailable."""
    def answer(state: LawiState):
        lh = last_human(state); text = lh.content if lh else ''
        hist = [{'role': m.type, 'content': m.content} for m in state.get('messages', [])[:-1] if m.type in ('human', 'ai')]
        hist = [{'role': 'user' if h['role'] == 'human' else 'assistant', 'content': h['content']} for h in hist]
        r = deps.answerer.respond(text, state.get('active_persona'), channel='whatsapp', history=hist)
        if r is None: return Command(goto='supervisor')
        body = r.text
        intake_s = state.get('intake') or {}
        step = intake_s.get('cursor')
        if intake_s.get('asked') and step and step != 'done':       # keep the intake on track: ask the pending question again
            from .intake import PROMPTS, _prompt
            again = ('Is it OK if we save your answers to prepare your trip?' if step == 'consent'
                     else (_prompt(step, state.get('market', 'A'))[0] if step in PROMPTS else ''))
            if again: body += '\n\nTo carry on with your trip plan: ' + again
        kw = {'buttons': r.options} if r.options else {}
        return Command(goto=END, update={'messages': [AIMessage(content=body, additional_kwargs=kw)], 'awaiting_user': True,
                                         'active_persona': r.persona})
    return answer


def make_concierge_router(deps):
    """concierge_router_node: pick the regional persona from keywords and detect flight intent. Pure rules, no model."""
    def concierge_router(state: LawiState):
        lh = last_human(state); text = lh.content if lh else ''
        intake_s = state.get('intake') or {}
        in_intake = bool(intake_s.get('asked')) and intake_s.get('cursor') != 'done'
        intent = detect_flight_intent(text, strict=in_intake)
        upd = {'active_persona': effective_persona(detect_persona(text, state.get('active_persona'), state.get('market')),
                                                    getattr(deps.answerer, 'active', DEFAULT_ACTIVE)),
               'flight_intent_detected': intent, 'flight_query': parse_flight_query(text) if intent else None}
        passport = detect_passport(text)
        if passport: upd['traveler_passport'] = passport
        return upd
    return concierge_router


def make_flight_agent(deps):
    def flight_agent(state: LawiState):
        lh = last_human(state); text = lh.content if lh else ''
        r = deps.flight.respond(text, state.get('traveler_passport'), deps.today)
        upd = {'messages': [AIMessage(content=r.text)], 'flight_response': r.text, 'affiliate_url': r.affiliate_url,
               'flight_intent_detected': False, 'awaiting_user': True}
        if r.flags: upd['flags'] = merge_flags(state, r.flags)
        return Command(goto=END, update=upd)
    return flight_agent


# ---------------------------------------------------------------- agent nodes
def make_intake(deps):
    def intake(state: LawiState):
        market = state.get('market', 'A'); phone = state.get('phone', '')
        brief = dict(state.get('trip_brief', {})); intake_s = dict(state.get('intake') or {})
        ap = dict(state.get('approval') or {})
        lh = last_human(state); text = lh.content if lh else ''
        base = {'market': market, 'persona': MARKET_PERSONA[market],
                'currency': state.get('currency') or detect_currency(phone)}
        # traveler confirmation of the designer-approved quote
        if intake_s.get('cursor') == 'done' and ap.get('designer_approved') and not ap.get('traveler_confirmed'):
            referral_mode = deps.mode == 'referral'
            q = public_view(state['quote'], referral=referral_mode)
            if not ap.get('confirmation_requested') and referral_mode:
                ap['confirmation_requested'] = True
                return {**base, 'messages': [AIMessage(content=estimate_message(state['quote'], state['itinerary']['title']),
                                                       additional_kwargs={'buttons': ['Yes, connect me', 'Change something']})],
                        'approval': ap, 'awaiting_user': True}
            if not ap.get('confirmation_requested'):
                msg = (f"Your trip is ready to confirm. Total {q['total']:,.2f} {q['currency']} "
                       f"({q['per_person']:,.2f} per person), valid until {q['expires_at']}. "
                       f"Not included: {', '.join(q['exclusions'][:3])} and more. Reply YES to confirm and I'll start your booking.")
                ap['confirmation_requested'] = True
                return {**base, 'messages': [AIMessage(content=msg)], 'approval': ap, 'awaiting_user': True}
            if is_yes(text):
                ap.update(traveler_confirmed=True, traveler_confirmed_at=deps.now.isoformat())
                if referral_mode:      # YES is explicit consent to share the listed details with an operator
                    ap.update(consent_to_share=True, consent_at=deps.now.isoformat(), consent_fields=[f for f, _ in SHARED])
                    return {**base, 'messages': [AIMessage(content='Thank you! Connecting you with a partner operator now.')], 'approval': ap, 'awaiting_user': False}
                return {**base, 'messages': [AIMessage(content='Thank you! Starting your booking now.')], 'approval': ap, 'awaiting_user': False}
            if is_no(text):
                return {**base, 'messages': [AIMessage(content="No problem. I'm asking a designer to talk it through with you.")],
                        'flags': merge_flags(state, ['handoff']), 'awaiting_user': False}
            return {**base, 'messages': [AIMessage(content='Please reply YES to confirm, or tell me what you would like to change.')], 'awaiting_user': True}
        # normal intake
        if not intake_s.get('asked'):
            t = deps.flow.start(market)
            return {**base, 'messages': [AIMessage(content=t['message'], additional_kwargs={'buttons': t['buttons']})], 'intake': {'cursor': 'consent', 'asked': True},
                    'trip_brief': brief, 'awaiting_user': True}
        pii = (lh.additional_kwargs.get('pii') if lh else None) or []
        if pii:   # redacted at ingestion; never reaches the model or the CRM
            return {**base, 'messages': [AIMessage(content="Thanks, but please don't share card or passport numbers in chat. I've removed them, and we'll send a secure link when it's needed.")],
                    'flags': merge_flags(state, ['pii_in_chat']), 'awaiting_user': True}
        t = deps.flow.process(intake_s['cursor'], True, text, brief, market, phone)
        new_brief = t['brief_updates'] or brief
        out = {**base, 'messages': [AIMessage(content=t['message'], additional_kwargs={'buttons': t['buttons']})], 'trip_brief': new_brief,
               'intake': {'cursor': t['cursor'], 'asked': True},
               'flags': merge_flags(state, t['flags'])}
        if new_brief.get('currency'): out['currency'] = new_brief['currency']
        if new_brief.get('language'): out['language'] = new_brief['language']
        out['awaiting_user'] = not (t['done'] or t['handoff'])
        if t['done']:
            deps.crm.upsert_brief(phone or 'anon', new_brief)
        return out
    return intake


def make_research(deps):
    def research(state: LawiState):
        r = run_research(state['trip_brief'], state.get('market', 'A'), deps.supplier, deps.kb, deps.ratesheets, deps.now)
        return Command(goto='supervisor', update={'research': r, 'flags': merge_flags(state, r['flags'])})
    return research


def make_planner(deps):
    def planner(state: LawiState):
        hint = state.get('planner_hint')
        p = plan(state['trip_brief'], state.get('market', 'A'), state['research'], deps.supplier, deps.kb, hint)
        upd = {'planner_hint': None}
        if hint == 'value': upd['replans'] = state.get('replans', 0) + 1
        if not p['selected']:
            upd.update(itinerary=None, itinerary_variants=[], flags=merge_flags(state, ['no_itinerary']))
        else:
            upd.update(itinerary=p['selected'], itinerary_variants=p['variants'])
        return Command(goto='supervisor', update=upd)
    return planner


def make_pricing(deps):
    def pricing(state: LawiState):
        b = state['trip_brief']
        q = build_quote(state['itinerary'], b, state.get('market', 'A'), b['currency'],
                        deps.today.isoformat(), deps.supplier, state.get('research'), deps.today)
        q['brief_sig'] = brief_sig(b)
        if deps.mode == 'referral':
            q['estimate'] = indicative_range(q)
        upd = {'quote': q, 'flags': merge_flags(state, q['internal']['flags'])}
        if q['status'] == 'needs_review' and 'over_budget' in q['internal']['reasons'] and state.get('replans', 0) < 1:
            upd['planner_hint'] = 'value'
        return Command(goto='supervisor', update=upd)
    return pricing


def make_human(deps):
    def human(state: LawiState):
        flags = list(state.get('flags', [])); blocking = sorted(set(flags) & BLOCKING)
        if blocking:   # a person takes over; pauses until a human resumes the graph
            ans = interrupt({'type': 'handoff', 'flags': blocking, 'brief': state.get('trip_brief'),
                             'market': state.get('market'), 'last_message': (last_human(state).content if last_human(state) else '')})
            if ans.get('resolved'):
                flags = [f for f in flags if f not in BLOCKING]
                return Command(goto='supervisor', update={'flags': flags, 'awaiting_user': False})
            return Command(goto=END, update={'awaiting_user': True})
        q = state['quote']
        ans = interrupt({'type': 'designer_review', 'itinerary': state['itinerary'],
                         'variants': [v['id'] for v in state.get('itinerary_variants', [])],
                         'mode': deps.mode, 'estimate': q.get('estimate'),
                         'operator_preview': (lambda o: o.name if o else None)(deps.operators.choose(state['trip_brief'], ['KE'], deps.today, seed=lead_id_for(state.get('phone', ''), q['id']))),
                         'quote_public': public_view(q, referral=(deps.mode == 'referral')), 'quote_internal': q['internal'],
                         'review_flags': flags, 'entry_requirements': (state.get('research') or {}).get('entry_requirements')})
        if ans.get('designer_approved'):
            return Command(goto='supervisor', update={'approval': {
                'designer_approved': True, 'quote_id': q['id'], 'traveler_confirmed': False,
                'senior_approved': bool(ans.get('senior_approved')), 'notes': ans.get('notes', '')}})
        return Command(goto='supervisor', update={'itinerary': None, 'quote': None,
                       'approval': {'designer_approved': False}, 'planner_hint': ans.get('notes') or 'redo'})
    return human


def make_concierge(deps):
    def concierge(state: LawiState):
        key = 'referral' if deps.mode == 'referral' else 'booking'
        holder = dict(state.get(key) or {}); trip = state.get('trip') or {}
        msgs, flags = [], list(state.get('flags', []))
        if not holder.get('pretrip_sent'):
            msgs.append(AIMessage(content=pretrip_pack(state.get('trip_brief'), holder, deps.mode, holder.get('operator_name'))['message']))
            holder['pretrip_sent'] = True
        else:
            lh = last_human(state)
            if lh:
                r = handle_traveler_message(lh.content, trip)
                msgs.append(AIMessage(content=r['message'])); flags = merge_flags({'flags': flags}, r['flags'])
        notified = set(holder.get('notified_events', []))
        for ev in scan_disruptions(trip, deps.flight_status):
            if ev['key'] in notified: continue
            opts = propose_rebooking_options(ev, trip.get('alternatives', []))
            names = ', '.join(o['flight'] for o in opts) or 'none yet'
            msgs.append(AIMessage(content=shorten(f"Update: flight {ev['flight']} is {ev['detail']}. Possible options: {names}. A person will confirm any change with you.")))
            flags = merge_flags({'flags': flags}, ['disruption']); notified.add(ev['key'])
        holder['notified_events'] = sorted(notified)
        return Command(goto='supervisor', update={'messages': msgs, key: holder, 'flags': flags, 'awaiting_user': True})
    return concierge


def make_referral(deps):
    """Referral mode: connect the traveler with a licensed partner operator after the designer approved
    the plan and the traveler agreed to share their details. No holds, no payments."""
    def referral(state: LawiState):
        q, ap = state.get('quote'), state.get('approval')
        reasons = check_referral_gates(q, ap, state.get('flags', []), deps.today)
        if reasons:
            return Command(goto='supervisor', update={'flags': merge_flags(state, ['gate_failed']),
                                                      'referral': {'status': 'blocked', 'reasons': reasons}})
        if (state.get('referral') or {}).get('status') == 'referred':
            return Command(goto='supervisor', update={})
        lid = lead_id_for(state.get('phone', ''), q['id'])
        op = deps.operators.choose(state['trip_brief'], ['KE'], deps.today, seed=lid)
        if not op:
            return Command(goto='supervisor', update={'flags': merge_flags(state, ['no_operator'])})
        if not deps.lead_sender.send(op, build_lead(state, op, lid)):
            return Command(goto='supervisor', update={'flags': merge_flags(state, ['lead_delivery_failed']),
                                                      'referral': {'status': 'delivery_failed', 'lead_id': lid, 'operator_id': op.id}})
        msg = (f"Done! I've shared your trip details with {op.name}, a licensed partner operator. They'll contact you on WhatsApp "
               "to confirm prices and availability. You can keep messaging me here with travel questions.")
        return Command(goto='supervisor', update={'awaiting_user': False, 'messages': [AIMessage(content=msg)], 'referral': {
            'status': 'referred', 'lead_id': lid, 'operator_id': op.id, 'operator_name': op.name,
            'referred_at': deps.now.isoformat(), 'shared': [f for f, _ in SHARED]}})
    return referral


# ---------------------------------------------------------------- booking subgraph (deterministic)
def make_booking_subgraph(deps):
    wf = deps.workflow

    def b_start(state: LawiState):
        if deps.mode == 'referral':     # defence in depth: the supervisor never routes here in referral mode
            return Command(goto=END, update={'flags': merge_flags(state, ['gate_failed']),
                                             'booking': {'status': 'blocked', 'reasons': ['booking_disabled_in_referral_mode']}})
        q, ap, b = state['quote'], state.get('approval'), state['trip_brief']
        key = f"{state.get('phone', 'anon')}:{q['id']}:booking"
        try:
            rec = wf.start(q, ap, state.get('flags', []), key, b.get('start_date'), deps.today)
        except GateError as e:
            return Command(goto=END, update={'flags': merge_flags(state, ['gate_failed']),
                                             'booking': {'status': 'blocked', 'reasons': e.reasons}})
        return Command(goto='b_finish' if rec['status'] == 'failed_compensated' else 'b_form', update={'booking': dict(rec)})

    def b_form(state: LawiState):
        rec = state['booking']
        data = interrupt({'type': 'traveler_form', 'booking_id': rec['id'], 'expected_travelers': rec['pax'],
                          'form_url': f"https://forms.example/secure/{rec['id']}", 'errors': rec.get('form_errors', [])})
        rec = wf.submit_traveler_data(rec['id'], data)
        return Command(goto='b_form' if rec['form_errors'] else 'b_pay', update={'booking': dict(rec)})

    def b_pay(state: LawiState):
        rec = state['booking']
        ev = interrupt({'type': 'await_payment', 'booking_id': rec['id'], 'payment_url': rec['payment']['url']})
        try:
            rec = wf.handle_payment_webhook(rec['id'], ev['payload'], ev['signature'])
        except ValueError:      # forged or mismatched webhook: ignore it and keep waiting
            return Command(goto='b_pay', update={})
        return Command(goto='b_finish', update={'booking': dict(rec)})

    def b_finish(state: LawiState):
        rec = state['booking']
        upd = {'booking': rec, 'messages': [AIMessage(content=booking_message(rec))]}
        if rec['status'] == 'failed_compensated':
            upd['flags'] = merge_flags(state, ['payment_problem'])
        return Command(goto=END, update=upd)

    g = StateGraph(LawiState)
    for name, fn in (('b_start', b_start), ('b_form', b_form), ('b_pay', b_pay), ('b_finish', b_finish)):
        g.add_node(name, fn)
    g.add_edge(START, 'b_start')
    return g.compile()


def build_graph(deps=None, checkpointer=None):
    deps = deps or Deps()
    b = StateGraph(LawiState)
    b.add_node('supervisor', make_supervisor(deps))
    for name, maker in (('research', make_research), ('planner', make_planner),
                        ('pricing', make_pricing), ('human', make_human), ('concierge', make_concierge),
                        ('referral', make_referral)):
        b.add_node(name, maker(deps))
    def intake_wrapped(state: LawiState):
        return Command(goto='supervisor', update=make_intake(deps)(state))
    b.add_node('intake', intake_wrapped)
    b.add_node('booking', make_booking_subgraph(deps))
    b.add_node('concierge_router', make_concierge_router(deps))
    b.add_node('flight_agent', make_flight_agent(deps))
    b.add_edge(START, 'concierge_router')
    b.add_node('answer', make_answer(deps))
    b.add_conditional_edges('concierge_router', make_route_after_router(deps),
                            {'flight_agent': 'flight_agent', 'answer': 'answer', 'supervisor': 'supervisor'})
    b.add_edge('booking', 'supervisor')
    # production: PostgresSaver.from_conn_string(DB_URL) so chats can pause for days
    return b.compile(checkpointer=checkpointer or MemorySaver())


# ---------------------------------------------------------------- convenience wrapper
class LawiApp:
    """Thin driver: ingest -> redact -> invoke -> inspect/resume interrupts."""
    def __init__(self, deps=None, thread_id='thread-1', checkpointer=None, graph=None):
        self.deps = deps or Deps()
        self.graph = graph or build_graph(self.deps, checkpointer)
        self.config = {'configurable': {'thread_id': thread_id}, 'recursion_limit': 60}

    def say(self, text, **initial):
        clean, found = redact_pii(text)    # redact BEFORE the graph or any checkpoint sees it
        update = {'messages': [HumanMessage(content=clean, additional_kwargs={'pii': found})],
                  'awaiting_user': False, **initial}
        return self.graph.invoke(update, self.config)

    def resume(self, value):
        from langgraph.types import Command as Cmd
        return self.graph.invoke(Cmd(resume=value), self.config)

    @property
    def state(self):
        return self.graph.get_state(self.config).values

    def pending(self):
        snap = self.graph.get_state(self.config)
        for t in snap.tasks:
            for i in t.interrupts:
                return i.value
        return None

    def last_reply(self):
        for m in reversed(self.state.get('messages', [])):
            if getattr(m, 'type', '') == 'ai': return m.content
        return None
