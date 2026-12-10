"""Builds a Conversations object for memory (dev, tests) or Postgres (production)."""
from langgraph.checkpoint.memory import MemorySaver
from ..graph import Deps, build_graph
from ..mock.payments import PaymentSandbox
from ..notify import (RecordingLeadSender, WebhookLeadSender, LogDesignerNotifier, WebhookDesignerNotifier)
from ..operators import default_registry
from ..db_helpers import MemoryDb, PgDb
from ..flight import FlightLogisticsAgent, TravelpayoutsClient
from ..webchat import build_web_graph
from ..answer import Answerer
from ..llm import make_llm
from ..persistence import DEV_PEPPER, thread_id_for, make_deps, schema_status
from .runner import Conversations, StoringLeadSender
from .store import MemoryServiceStore, PgServiceStore
from .whatsapp import WhatsAppClient, RecordingClient


def build_conversations(settings, *, rt=None, wa=None, designer_notifier=None, lead_sender=None, operators=None,
                        supplier=None, payments=None, checkpointer=None, payment_verifier=None, db=None, flight=None, llm=None, **deps_kw):
    operators = operators or default_registry()
    operators.validate(production=settings.production)
    inner = lead_sender or (WebhookLeadSender(settings.lead_webhook_url) if settings.lead_webhook_url else RecordingLeadSender())
    if rt is not None:
        store, pepper = PgServiceStore(rt.pool, rt.vault), rt.settings.thread_pepper
    else:
        if settings.production:
            raise RuntimeError('production requires Postgres (set LAWI_DATABASE_URL)')
        store, pepper = MemoryServiceStore(), DEV_PEPPER
    db = db or (PgDb(rt.pool) if rt is not None else MemoryDb())
    if flight is None:
        watch = {}
        if settings.datv_watchlist_path:
            import json
            watch = json.load(open(settings.datv_watchlist_path))
        flight = FlightLogisticsAgent(client=TravelpayoutsClient(settings.travelpayouts_token, settings.travelpayouts_marker),
                                      airlines=lambda: db.kb_list('airlines', limit=50), watchlist=watch, marker=settings.travelpayouts_marker)
    client = llm if llm is not None else (make_llm(settings.anthropic_api_key, settings.llm_model) if settings.llm != 'off' else None)
    kill = lambda: store.lookup('kill', 'all') is not None or store.lookup('kill', 'llm') is not None     # global switch, checked on every turn
    answerer = Answerer(db, client, mode=settings.llm, active=settings.active_personas, killed=kill)
    deps_kw.update(db=db, flight=flight, answerer=answerer)
    thread_for = lambda phone: thread_id_for(phone, settings.case_number, pepper)
    storing = StoringLeadSender(inner, store, thread_for)
    kw = dict(mode=settings.mode, operators=operators, lead_sender=storing, **deps_kw)
    if rt is not None:
        deps, cp = make_deps(rt, supplier, payments, **kw), rt.saver
    else:
        if supplier is not None: kw['supplier'] = supplier
        if payments is not None: kw['payments'] = payments
        deps, cp = Deps(**kw), checkpointer or MemorySaver()
    graph = build_graph(deps, cp)
    if wa is None:
        wa = RecordingClient() if settings.dev else WhatsAppClient(settings.wa_token, settings.wa_phone_number_id, settings.graph_version)
    if designer_notifier is None:
        designer_notifier = (WebhookDesignerNotifier(settings.alert_webhook_url, settings.public_base_url + '/admin/queue')
                             if settings.alert_webhook_url else LogDesignerNotifier())
    verifier = payment_verifier or (lambda raw, sig: PaymentSandbox.verify_webhook(raw.decode(), sig))
    ready = (lambda: schema_status(rt.pool)['ok']) if rt is not None else None
    return Conversations(graph=graph, deps=deps, store=store, wa=wa, notifier=designer_notifier, settings=settings,
                         pepper=pepper, lead_inner=inner, payment_verifier=verifier, ready_check=ready,
                         web_graph=build_web_graph(db, flight, answerer, settings.active_personas), flight=flight)
