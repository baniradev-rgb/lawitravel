"""FastAPI service for Lawi Travel.

  GET/POST /webhooks/whatsapp      Meta webhook (verification + signed inbound messages)
  POST     /webhooks/payments      payment gateway webhook            (full mode only)
  GET/POST /forms/traveler/{token} secure traveler form               (full mode only)
  /admin/*                         designer and operator console API  (Bearer token)
  GET      /healthz, /readyz       liveness and readiness
  /dev/*                           local outbox (LAWI_DEV=1 only)

Run:  uvicorn lawi.service.app:app_factory --factory --host 0.0.0.0 --port 8000"""
import hmac, json, logging, os
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, constr, conint

from ..personas import prompt_payload, PERSONAS
from ..db_helpers import ConsentError, KB_TABLES
from ..webchat import public_row
from .forms import TokenError, TravelerForm
from .runner import Conflict, NotFound, Unauthorized
from .settings import ServiceSettings
from .whatsapp import parse_webhook, verify_signature
from .wiring import build_conversations

log = logging.getLogger('lawi.service')
FORM_MAX_BYTES = 64 * 1024


class Decision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    designer_approved: bool
    notes: constr(max_length=500) = ''
    senior_approved: bool = False


class Resolve(BaseModel):
    model_config = ConfigDict(extra='forbid')
    resolved: bool


class ChatIn(BaseModel):
    model_config = ConfigDict(extra='ignore')          # the website may add fields
    session_id: constr(min_length=8, max_length=64, pattern=r'^[A-Za-z0-9_-]+$')
    message: constr(min_length=1, max_length=1000)
    persona: Optional[constr(max_length=20)] = None


class LeadIn(BaseModel):
    model_config = ConfigDict(extra='ignore')
    name: constr(min_length=1, max_length=120)
    whatsapp: constr(pattern=r'^\+?[0-9 ()-]{7,20}$')
    travel_when: Optional[constr(max_length=100)] = None
    adults: Optional[conint(ge=0, le=40)] = None
    children: Optional[conint(ge=0, le=40)] = None
    budget: Optional[constr(max_length=100)] = None
    interest: Optional[constr(max_length=300)] = None
    persona: Optional[constr(max_length=20)] = None
    consent: bool = False
    source: Optional[constr(max_length=60)] = None


class QuoteLine(BaseModel):
    model_config = ConfigDict(extra='forbid')
    description: constr(min_length=1, max_length=300)
    amount: float = Field(ge=0)


class QuoteIn(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: constr(max_length=200) = ''
    currency: constr(min_length=3, max_length=3)
    valid_until: constr(pattern=r'^\d{4}-\d{2}-\d{2}$')
    lines: list[QuoteLine] = Field(min_length=1, max_length=40)
    total: Optional[float] = None
    exclusions: list[constr(max_length=200)] = []
    notes: constr(max_length=1000) = ''


class ResolveQuote(BaseModel):
    """Spec contract (designer_name, status, partner_quote_url, quote_summary, whatsapp_message) plus quote_id.
    The older body {quote, traveler_name} still works: it renders and sends a simple PDF in one step."""
    model_config = ConfigDict(extra='forbid')
    quote: Optional[QuoteIn] = None
    traveler_name: constr(max_length=120) = ''
    owner: constr(max_length=100) = ''
    designer_name: constr(max_length=80) = ''
    status: Optional[constr(pattern=r'^(resolved|Resolved)$')] = None
    quote_id: Optional[constr(max_length=40)] = None
    partner_quote_url: constr(max_length=300) = ''
    quote_summary: constr(max_length=300) = ''
    whatsapp_message: Optional[constr(min_length=1, max_length=1000)] = None


class DesignerItem(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: constr(min_length=1, max_length=200)
    notes: constr(max_length=200) = ''
    amount: float = Field(ge=0, le=10_000_000)
    included: bool = True


class DesignerPartner(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: constr(min_length=1, max_length=120)
    license_no: constr(max_length=80) = ''
    items: list[DesignerItem] = Field(max_length=60)


class DesignerQuote(BaseModel):
    model_config = ConfigDict(extra='forbid')
    traveler_name: constr(max_length=120) = ''
    persona: constr(max_length=20) = ''
    corridor: constr(max_length=200) = ''
    dates: constr(max_length=100) = ''
    pax: conint(ge=1, le=40)
    currency: constr(min_length=3, max_length=3) = 'USD'
    valid_until: constr(pattern=r'^\d{4}-\d{2}-\d{2}$')
    partners: list[DesignerPartner] = Field(min_length=1, max_length=8)
    exclusions: list[constr(max_length=200)] = Field(default=[], max_length=20)
    commission_pct: float = Field(default=15, ge=0, le=25)
    deposit_pct: float = Field(default=30, ge=0, le=100)
    deposit_fee: float = Field(default=0, ge=0, le=10000)
    show_commission: bool = True
    payment_instructions: constr(max_length=600) = ''
    notes: constr(max_length=1000) = ''
    designer_name: constr(max_length=80) = ''


class SaveQuote(BaseModel):
    model_config = ConfigDict(extra='forbid')
    thread_id: constr(min_length=3, max_length=80)
    quote_id: Optional[constr(max_length=40)] = None
    quote: DesignerQuote


class SendQuote(BaseModel):
    model_config = ConfigDict(extra='forbid')
    format: constr(pattern=r'^(pdf|image)$')
    message: constr(max_length=1000) = ''
    confirm_no_consent: bool = False


class Reply(BaseModel):
    model_config = ConfigDict(extra='forbid')
    text: constr(min_length=1, max_length=1000)


def create_app(settings: ServiceSettings, *, conversations=None, pg_settings=None, **wiring) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        if conversations is not None:
            app.state.conv = conversations; yield; return
        if pg_settings is not None:
            from ..persistence import open_runtime
            with open_runtime(pg_settings) as rt:
                app.state.conv = build_conversations(settings, rt=rt, **wiring); yield
        else:
            app.state.conv = build_conversations(settings, **wiring); yield

    app = FastAPI(title='Lawi Travel agents', lifespan=lifespan, docs_url='/docs' if not settings.production else None,
                  redoc_url=None, openapi_url='/openapi.json' if not settings.production else None)
    if conversations is not None:
        app.state.conv = conversations
    if settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=['GET', 'POST', 'OPTIONS'], expose_headers=['Content-Disposition'],
                           allow_headers=['content-type', 'authorization'], max_age=600)

    @app.middleware('http')
    async def guards(request: Request, call_next):
        cl = request.headers.get('content-length')
        limit = FORM_MAX_BYTES if request.url.path.startswith('/forms/') else settings.max_body_bytes
        if cl and cl.isdigit() and int(cl) > limit:
            return JSONResponse(status_code=413, content={'detail': 'request too large'})
        resp = await call_next(request)
        resp.headers['X-Content-Type-Options'] = 'nosniff'
        resp.headers['Cache-Control'] = 'no-store'
        resp.headers['Referrer-Policy'] = 'no-referrer'
        if settings.production:
            resp.headers['Strict-Transport-Security'] = 'max-age=63072000; includeSubDomains'
        return resp

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):      # never echo the input: it may be passport data
        return JSONResponse(status_code=422, content={'detail': [{'loc': e['loc'], 'msg': e['msg'], 'type': e['type']} for e in exc.errors()]})

    @app.exception_handler(Conflict)
    async def _c(request, exc): return JSONResponse(status_code=409, content={'detail': str(exc)})

    @app.exception_handler(NotFound)
    async def _n(request, exc): return JSONResponse(status_code=404, content={'detail': str(exc)})

    @app.exception_handler(Unauthorized)
    async def _u(request, exc): return JSONResponse(status_code=401, content={'detail': 'unauthorized'})

    @app.exception_handler(TokenError)
    async def _t(request, exc): return JSONResponse(status_code=400, content={'detail': 'this link is invalid or has expired'})

    def conv(request: Request):
        return request.app.state.conv

    def admin(request: Request):
        """Bearer auth. Returns who is calling: a designer name (LAWI_DESIGNER_TOKENS) or 'admin' (LAWI_ADMIN_TOKEN)."""
        tokens = dict(settings.designer_tokens)
        if settings.admin_token: tokens.setdefault('admin', settings.admin_token)
        if not tokens:
            raise HTTPException(503, 'admin API is disabled: set LAWI_ADMIN_TOKEN or LAWI_DESIGNER_TOKENS')
        auth = request.headers.get('authorization', '')
        if auth.startswith('Bearer '):
            got = auth[7:]
            who = None
            for name, tok in tokens.items():          # compare against every token: no early exit on the first match
                if hmac.compare_digest(got, tok): who = who or name
            if who: return who
        raise HTTPException(401, 'unauthorized')

    def full_mode_only():
        if settings.mode != 'full':
            raise HTTPException(404, 'not found')

    # ------------------------------------------------------------ health
    @app.get('/healthz')
    async def healthz():
        return {'status': 'ok', 'mode': settings.mode}

    @app.get('/readyz')
    async def readyz(c=Depends(conv)):
        ok = await run_in_threadpool(c.ready_check)
        if not ok: raise HTTPException(503, 'database schema not ready')
        return {'status': 'ready'}

    @app.get('/')
    @app.get('/api/health')
    async def health(c=Depends(conv)):
        h = await run_in_threadpool(c.health)
        return JSONResponse(status_code=200 if h['status'] == 'ok' else 503, content=h)

    # ------------------------------------------------------------ WhatsApp
    @app.get('/webhooks/whatsapp')
    @app.get('/api/whatsapp/webhook')
    async def verify(mode: Optional[str] = Query(None, alias='hub.mode'), token: Optional[str] = Query(None, alias='hub.verify_token'),
                     challenge: Optional[str] = Query(None, alias='hub.challenge')):
        if mode == 'subscribe' and settings.verify_token and token and hmac.compare_digest(token, settings.verify_token):
            return PlainTextResponse(challenge or '')
        raise HTTPException(403, 'verification failed')

    @app.post('/webhooks/whatsapp')
    @app.post('/api/whatsapp/webhook')
    async def inbound(request: Request, background: BackgroundTasks, c=Depends(conv)):
        raw = await request.body()
        if len(raw) > settings.max_body_bytes: raise HTTPException(413, 'request too large')
        if not verify_signature(raw, request.headers.get('x-hub-signature-256'), settings.app_secret):
            log.warning('event=webhook_bad_signature')
            raise HTTPException(403, 'invalid signature')
        try:
            messages = parse_webhook(json.loads(raw))
        except (json.JSONDecodeError, AttributeError):
            raise HTTPException(400, 'malformed body')
        for m in messages:                         # answer Meta at once; process in the background (Meta retries are deduped)
            background.add_task(c.handle_inbound, m)
        return {'received': len(messages)}

    # ------------------------------------------------------------ website: chat, leads, flights, knowledge base
    def client_key(request: Request):
        return request.client.host if request.client else 'unknown'

    @app.post('/api/chat')
    @app.post('/api/web-chat')              # the path the website's config.js uses today
    async def chat(body: ChatIn, request: Request, c=Depends(conv)):
        return await run_in_threadpool(c.web_chat, body.session_id, body.message, body.persona, client_key(request))

    @app.post('/api/leads')
    async def web_lead(body: LeadIn, request: Request, c=Depends(conv)):
        if body.consent is not True:
            raise HTTPException(422, 'consent is required to store your details')
        kids = f", {body.children} children" if body.children else ''
        lead = {'name': body.name, 'whatsapp': body.whatsapp, 'travel_dates': body.travel_when, 'budget': body.budget,
                'group_size': f"{body.adults or 0} adults{kids}", 'interests': body.interest,
                'notes': f"persona={body.persona or ''}; source={body.source or 'website'}"}
        try:
            return await run_in_threadpool(c.web_lead, lead, body.consent, client_key(request))
        except ConsentError:
            raise HTTPException(422, 'consent is required to store your details')

    @app.get('/api/flights/estimate')
    async def flights_estimate(request: Request, origin: constr(pattern=r'^[A-Za-z]{3}$'), destination: constr(pattern=r'^[A-Za-z]{3}$'),
                               depart: Optional[constr(pattern=r'^\d{4}-\d{2}(-\d{2})?$')] = None,
                               ret: Optional[constr(pattern=r'^\d{4}-\d{2}(-\d{2})?$')] = Query(None, alias='return'), c=Depends(conv)):
        if c.web_limiter.check('flights:' + client_key(request)) != 'ok': raise HTTPException(429, 'too many requests')
        return await run_in_threadpool(c.flight_estimate, origin.upper(), destination.upper(), depart, ret)

    def kb_endpoint(path, table, extra=()):
        eq, like, mx, _, _ = KB_TABLES[table]
        params = list(eq) + list(like) + list(mx)

        async def handler(request: Request, q: Optional[constr(max_length=80)] = None, limit: conint(ge=1, le=100) = 25, c=Depends(conv)):
            filters = {k: v for k, v in request.query_params.items() if k in params}
            rows = await run_in_threadpool(c.deps.db.kb_list, table, filters, q, limit)
            return {'items': [public_row(r) for r in rows], 'count': len(rows),
                    'note': 'Prices are "from" figures with a basis and a verification date. Confirm with a designer.'}
        app.get(path)(handler)

    for path, table in (('/api/kb/destinations', 'destinations'), ('/api/kb/hotels', 'hotels_and_lodges'),
                        ('/api/kb/experiences', 'experiences'), ('/api/kb/transfers', 'airport_transfers'),
                        ('/api/kb/airlines', 'airlines'), ('/api/kb/car-rentals', 'car_rentals')):
        kb_endpoint(path, table)

    @app.get('/api/prompts/{persona_name}', dependencies=[Depends(admin)])      # admin only: prompts must not be public
    async def prompts(persona_name: str):
        p = prompt_payload(persona_name)
        if not p: raise HTTPException(404, 'unknown persona')
        return p

    # ------------------------------------------------------------ payments and forms (full mode)
    @app.post('/webhooks/payments', dependencies=[Depends(full_mode_only)])
    async def payments(request: Request, c=Depends(conv)):
        raw = await request.body()
        sig = request.headers.get('x-signature', '')
        return {'status': await run_in_threadpool(c.payment_webhook, raw, sig)}

    @app.get('/forms/traveler/{token}', dependencies=[Depends(full_mode_only)])
    async def form_info(token: str, c=Depends(conv)):
        return await run_in_threadpool(c.form_info, token)

    @app.post('/forms/traveler/{token}', dependencies=[Depends(full_mode_only)])
    async def form_submit(token: str, form: TravelerForm, c=Depends(conv)):
        result = await run_in_threadpool(c.submit_form, token, form.model_dump(mode='json'))
        if not result['ok']:
            return JSONResponse(status_code=422, content={'detail': result['errors']})
        return result

    # ------------------------------------------------------------ admin
    @app.get('/admin/queue', dependencies=[Depends(admin)])
    async def queue(c=Depends(conv)):
        return {'items': await run_in_threadpool(c.queue)}

    @app.get('/admin/threads/{thread_id}', dependencies=[Depends(admin)])
    async def thread(thread_id: str, c=Depends(conv)):
        return await run_in_threadpool(c.thread_detail, thread_id)

    @app.post('/admin/threads/{thread_id}/decision', dependencies=[Depends(admin)])
    async def decision(thread_id: str, d: Decision, c=Depends(conv)):
        return await run_in_threadpool(c.designer_decide, thread_id, d.model_dump())

    @app.post('/admin/threads/{thread_id}/resolve', dependencies=[Depends(admin)])
    async def resolve(thread_id: str, r: Resolve, c=Depends(conv)):
        return await run_in_threadpool(c.resolve_handoff, thread_id, r.resolved)

    @app.post('/admin/threads/{thread_id}/reply', dependencies=[Depends(admin)])
    async def reply(thread_id: str, r: Reply, c=Depends(conv)):
        return await run_in_threadpool(c.human_reply, thread_id, r.text)

    @app.get('/api/admin/handoffs', dependencies=[Depends(admin)])
    async def handoffs(status: Optional[str] = None, c=Depends(conv)):
        return {'items': await run_in_threadpool(c.list_handoffs, status)}

    @app.get('/api/admin/threads/{thread_id}', dependencies=[Depends(admin)])
    async def thread_v8(thread_id: str, c=Depends(conv)):
        return await run_in_threadpool(c.thread_detail, thread_id)

    @app.post('/api/admin/handoffs/{thread_id}/resolve')
    async def resolve_handoff_v8(thread_id: str, body: ResolveQuote, actor: str = Depends(admin), c=Depends(conv)):
        who = body.designer_name or body.owner or actor
        if body.quote is not None:                  # older one-step contract: render and send a simple PDF
            return await run_in_threadpool(c.resolve_quote_handoff, thread_id, body.quote.model_dump(), body.traveler_name, who)
        return await run_in_threadpool(c.resolve_v8, thread_id, who, body.quote_id, body.whatsapp_message, body.quote_summary, body.partner_quote_url)

    # ---- designer quotes: save, list, preview/download, send, audit
    @app.get('/api/admin/operators')
    async def operators(actor: str = Depends(admin), c=Depends(conv)):
        return {'items': await run_in_threadpool(c.operators)}

    @app.post('/api/admin/quotes')
    async def quote_save(body: SaveQuote, actor: str = Depends(admin), c=Depends(conv)):
        return await run_in_threadpool(c.quote_save, body.thread_id, body.quote.model_dump(), actor, body.quote_id)

    @app.get('/api/admin/quotes')
    async def quote_list(thread_id: str, actor: str = Depends(admin), c=Depends(conv)):
        return {'items': await run_in_threadpool(c.quote_list, thread_id)}

    @app.get('/api/admin/quotes/{quote_id}')
    async def quote_get(quote_id: str, actor: str = Depends(admin), c=Depends(conv)):
        return await run_in_threadpool(c.quote_get, quote_id)

    @app.get('/api/admin/quotes/{quote_id}/{kind}')
    async def quote_file(quote_id: str, kind: str, download: bool = False, actor: str = Depends(admin), c=Depends(conv)):
        if kind not in ('pdf', 'image'): raise HTTPException(404, 'not found')
        blob, mime, name = await run_in_threadpool(c.quote_file, quote_id, kind, actor, download)
        return Response(blob, media_type=mime, headers={'Content-Disposition': f'{"attachment" if download else "inline"}; filename="{name}"'})

    @app.post('/api/admin/quotes/{quote_id}/send')
    async def quote_send(quote_id: str, body: SendQuote, actor: str = Depends(admin), c=Depends(conv)):
        return await run_in_threadpool(c.quote_send, quote_id, body.format, actor, body.message or None, body.confirm_no_consent)

    @app.get('/api/admin/audit')
    async def audit(thread_id: Optional[str] = None, actor: str = Depends(admin), c=Depends(conv)):
        return {'items': await run_in_threadpool(c.audit, thread_id)}

    @app.get('/admin/leads', dependencies=[Depends(admin)])
    async def leads(status: Optional[str] = None, c=Depends(conv)):
        return {'items': await run_in_threadpool(c.leads, status)}

    @app.post('/admin/leads/{lead_id}/retry', dependencies=[Depends(admin)])
    async def retry(lead_id: str, c=Depends(conv)):
        return await run_in_threadpool(c.retry_lead, lead_id)

    # ------------------------------------------------------------ dev only
    if settings.dev:
        @app.get('/dev/outbox')
        async def outbox(to: Optional[str] = None, c=Depends(conv)):
            ob = c.wa.outbox
            return {'items': [m for m in ob if to in (None, m['to'])]}

        @app.get('/dev/leads')
        async def dev_leads(c=Depends(conv)):
            return {'items': c.leads()}

    return app


def app_factory():
    """uvicorn entry point: reads everything from the environment."""
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    settings = ServiceSettings.from_env()
    pg = None
    if os.getenv('LAWI_DATABASE_URL'):
        from ..persistence import PgSettings
        pg = PgSettings.from_env()
    return create_app(settings, pg_settings=pg)
