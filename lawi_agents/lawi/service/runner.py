"""Conversations: everything between an inbound WhatsApp message and the LangGraph app.
Synchronous on purpose (the FastAPI layer runs it in worker threads). Responsibilities:
dedupe, opt-out, rate limiting, per-conversation locking, delivering replies (with buttons),
queueing work for humans, signed form links, payment webhooks, designer decisions, leads.

Privacy rule for this module: never log message text, names or phone numbers."""
import json, logging, re, threading, time
from collections import defaultdict, deque

from ..graph import LawiApp
from ..persistence import thread_id_for
from ..security import redact_pii
from ..safety import check_prompt_safety
from ..personas import persona_key
from ..intents import detect_booking_intent
from ..intake import is_yes, is_no
from ..pdfquote import render_quote_pdf, QuoteError
from .. import quotes as Q
import uuid
from .forms import make_token, read_token
from .whatsapp import WindowClosed, SendError

log = logging.getLogger('lawi.service')


class Conflict(Exception): pass
class NotFound(Exception): pass
class Unauthorized(Exception): pass


LOCAL_PREFIXES = ('+254', '+27', '+255', '+256', '+250', '+260')
MSG_UNSUPPORTED = {
    'audio': "I can't listen to voice notes yet. Could you type your message instead?",
    'image': "I can't view images here yet. Could you describe it in a message?",
}
MSG_GENERIC_UNSUPPORTED = "I can only read text messages for now. Could you type that for me?"
MSG_WAITING = {
    'designer_review': "Thanks! A designer is still reviewing your plan. I'll message you here as soon as it's ready.",
    'handoff': 'A person from our team has your conversation and will reply here soon.',
}
MSG_SORRY = "Sorry, something went wrong on our side. A person on our team will follow up with you here."
MSG_RATE = "You're sending messages very quickly. Please give me a moment to catch up."
MSG_OPT_OUT = "Understood. I've stopped messaging you and deleted the details we had saved. Message us again any time to restart."
MSG_HANDOFF = ("Thank you. A Lawi designer will take over this chat and prepare your official quote here on WhatsApp. "
               "To keep your name and trip details so they can follow up, reply YES. Reply NO and we'll use this chat only.")
MSG_CONSENT_YES = "Thanks, your details are saved so your designer can follow up. Reply STOP any time and we'll delete them."
MSG_CONSENT_NO = "No problem, nothing has been saved. Your designer will continue in this chat."
MSG_CONSENT_AGAIN = "Please reply YES to let us keep your details for your designer, or NO to continue without saving them."


class RateLimiter:
    """Sliding window per sender. In-memory: with several instances, limits apply per instance."""
    def __init__(self, per_minute, clock=time.monotonic):
        self.limit, self.clock, self._hits, self._lock, self._warned = per_minute, clock, defaultdict(deque), threading.Lock(), {}

    def check(self, key):
        """Returns 'ok', 'warn' (first blocked message in this window) or 'drop'."""
        with self._lock:
            now, q = self.clock(), self._hits[key]
            while q and now - q[0] > 60: q.popleft()
            if len(q) < self.limit:
                q.append(now); self._warned.pop(key, None); return 'ok'
            if key not in self._warned:
                self._warned[key] = now; return 'warn'
            return 'drop'


def infer_market(phone, referral, ad_markets, default):
    sid = (referral or {}).get('source_id')
    if sid and sid in ad_markets:
        return ad_markets[sid]
    return 'C' if phone.startswith(LOCAL_PREFIXES) else default


class StoringLeadSender:
    """Wraps the real lead channel so every lead is stored (encrypted in Postgres) and can be retried."""
    def __init__(self, inner, store, thread_for):
        self.inner, self.store, self.thread_for = inner, store, thread_for

    def send(self, operator, lead):
        ok = self.inner.send(operator, lead)
        self.store.lead_save(lead['lead_id'], self.thread_for(lead['whatsapp']), operator.id, lead, 'sent' if ok else 'failed')
        return ok


class Conversations:
    def __init__(self, *, graph, deps, store, wa, notifier, settings, pepper, lead_inner, payment_verifier, ready_check=None, web_graph=None, flight=None):
        self.graph, self.deps, self.store, self.wa, self.notifier = graph, deps, store, wa, notifier
        self.settings, self.pepper, self.lead_inner, self.payment_verifier = settings, pepper, lead_inner, payment_verifier
        self.limiter = RateLimiter(settings.rate_limit_per_min)
        self.ready_check = ready_check or (lambda: True)
        self.web_graph, self.flight = web_graph, flight
        self.web_limiter = RateLimiter(settings.web_rate_limit_per_min)

    # ------------------------------------------------------------ helpers
    def thread_for(self, phone):
        return thread_id_for(phone, self.settings.case_number, self.pepper)

    def _app(self, thread_id):
        return LawiApp(self.deps, thread_id, graph=self.graph)

    @staticmethod
    def _new_ai(app, before):
        return [m for m in app.state.get('messages', [])[before:] if m.type == 'ai']

    def _form_url(self, thread_id, booking_id):
        return f"{self.settings.forms_base_url}/t/{make_token(self.settings.form_secret, thread_id, booking_id)}"

    def _send(self, to, thread_id, body, options=None):
        try:
            self.wa.send(to, body, options or [])
            return True
        except WindowClosed:
            if self.settings.reopen_template:
                try: self.wa.send_template(to, self.settings.reopen_template)
                except SendError: pass
            self._delivery_failed(thread_id, 'window_closed')
        except SendError:
            self._delivery_failed(thread_id, 'send_error')
        return False

    def _delivery_failed(self, thread_id, why):
        key = thread_id + '~delivery'
        log.warning('event=delivery_failed thread=%s why=%s', thread_id[:11], why)
        if self.store.queue_open(key, 'delivery_failed', {'why': why}):
            self.notifier.alert(thread_id, 'delivery_failed', {'why': why})

    def _deliver(self, to, thread_id, messages):
        for m in messages:
            if not self._send(to, thread_id, m.content, (m.additional_kwargs or {}).get('buttons')):
                return False
        return True

    def _fail(self, thread_id, to, kind):
        if self.store.queue_open(thread_id + '~error', kind, {}):
            self.notifier.alert(thread_id, kind, {})
        try: self.wa.send(to, MSG_SORRY, [])
        except Exception: pass

    # ------------------------------------------------------------ inbound WhatsApp
    def handle_inbound(self, m):
        if not m.msg_id: return 'ignored'
        if not self.store.mark_seen(m.msg_id): return 'duplicate'
        thread_id = self.thread_for(m.sender)
        try:
            return self._handle(m, thread_id)
        except Exception as e:           # the webhook already answered 200: tell the traveler and the team
            log.error('event=inbound_error thread=%s msg=%s error=%s', thread_id[:11], m.msg_id[-6:], type(e).__name__)
            self._fail(thread_id, m.sender, 'processing_error')
            return 'error'

    def _handle(self, m, thread_id):
        optout_key = thread_id_for(m.sender, 0, self.pepper)
        if self.store.lookup('optout', optout_key) is not None:
            return 'opted_out'
        if m.kind != 'text' or not m.text.strip():
            self._send(m.sender, thread_id, MSG_UNSUPPORTED.get(m.kind, MSG_GENERIC_UNSUPPORTED)); return 'unsupported'
        verdict = self.limiter.check(m.sender)
        if verdict != 'ok':
            if verdict == 'warn': self._send(m.sender, thread_id, MSG_RATE)
            return 'rate_limited'
        if re.fullmatch(r'\s*stop\s*', m.text, re.I):
            self.store.claim('optout', optout_key, thread_id)
            self._forget(m.sender, thread_id)
            if self.store.queue_open(thread_id + '~optout', 'opt_out', {}):
                self.notifier.alert(thread_id, 'opt_out', {})
            self._send(m.sender, thread_id, MSG_OPT_OUT); return 'opt_out'
        with self.store.lock(thread_id):
            if self.store.lookup('consent_pending', thread_id) is not None:
                return self._consent_reply(thread_id, m)
            if self.store.lookup('human_active', thread_id) is not None:     # a designer has the chat: the bot stays quiet
                clean, _ = redact_pii(m.text)
                self.store.queue_add_waiting(thread_id, clean[:500])
                return 'human_active'
            app = self._app(thread_id); st = app.state
            pending = app.pending()
            if pending:
                return self._while_waiting(thread_id, app, m, pending)
            safety = check_prompt_safety(m.text)
            if not safety.ok:
                log.info('event=safety_blocked thread=%s category=%s', thread_id[:11], safety.category)
                self._send(m.sender, thread_id, safety.reply)
                return 'blocked_' + safety.category
            if detect_booking_intent(m.text):
                return self._start_handoff(thread_id, app, m, 'booking_or_quote_request')
            before = len(st.get('messages', []))
            init = {} if st.get('market') else {'market': infer_market(m.sender, m.referral, self.settings.ad_markets, self.settings.default_market),
                                                'phone': m.sender}
            app.say(m.text, **init)
            self._deliver(m.sender, thread_id, self._new_ai(app, before))
            self._sync_pending(thread_id, app)
        log.info('event=inbound_processed thread=%s msg=%s', thread_id[:11], m.msg_id[-6:])
        return 'processed'

    # ------------------------------------------------------------ app-v8: human handoff, consent, STOP
    def _forget(self, phone, thread_id):
        """STOP: delete the leads and handoffs rows, the conversation checkpoints and the pause flags."""
        try: self.deps.db.forget(phone)
        except Exception as e: log.error('event=forget_failed thread=%s error=%s', thread_id[:11], type(e).__name__)
        for kind in ('human_active', 'consent_pending'): self.store.release(kind, thread_id)
        try: self.graph.checkpointer.delete_thread(thread_id)
        except Exception: pass
        self.store.queue_close(thread_id)

    def _start_handoff(self, thread_id, app, m, reason):
        """Booking intent or a quote request: pause the bot (human_active), log to handoffs_log, ask for storage consent."""
        clean, _ = redact_pii(m.text)
        self.store.claim('human_active', thread_id, thread_id)
        self.store.claim('consent_pending', thread_id, thread_id)
        try: self.deps.db.log_handoff(m.sender, reason, clean[:500])
        except Exception as e: log.error('event=handoff_log_failed thread=%s error=%s', thread_id[:11], type(e).__name__)
        summary = {'market': app.state.get('market'), 'mode': self.settings.mode, 'flags': ['quote_or_booking_request']}
        if self.store.queue_open(thread_id, 'handoff', summary): self.notifier.alert(thread_id, 'handoff', summary)
        self._send(m.sender, thread_id, MSG_HANDOFF, ['Yes', 'No'])
        log.info('event=handoff_started thread=%s reason=%s', thread_id[:11], reason)
        return 'handoff'

    def _consent_reply(self, thread_id, m):
        """Only an explicit YES stores the traveler's details (db_save_lead is consent-gated again inside)."""
        if is_yes(m.text):
            brief = (self._app(thread_id).state or {}).get('trip_brief') or {}
            lead = {'whatsapp': m.sender, 'name': brief.get('contact_name'), 'email': brief.get('contact_email'),
                    'travel_dates': ' to '.join(x for x in (brief.get('start_date'), brief.get('end_date')) if x) or None,
                    'group_size': str(brief.get('adults') or '') or None, 'budget': str(brief.get('budget_pp') or '') or None,
                    'interests': ', '.join(brief.get('interests') or []) or None, 'origin_country': brief.get('residence')}
            self.deps.db.save_lead(lead, consent=True)
            self.store.release('consent_pending', thread_id)
            self._send(m.sender, thread_id, MSG_CONSENT_YES); return 'consent_yes'
        if is_no(m.text):
            self.store.release('consent_pending', thread_id)
            self._send(m.sender, thread_id, MSG_CONSENT_NO); return 'consent_no'
        self._send(m.sender, thread_id, MSG_CONSENT_AGAIN); return 'consent_again'

    def _traveler_view(self, thread_id):
        st = self._app(thread_id).state or {}; b = st.get('trip_brief') or {}
        return {'name': b.get('contact_name'), 'persona': st.get('active_persona') or {'A': 'kito', 'B': 'nia', 'C': 'kito'}.get(st.get('market'), 'kito'),
                'brief': {k: b.get(k) for k in ('start_date', 'end_date', 'adults', 'children_ages', 'budget_pp', 'currency', 'interests', 'residence', 'style', 'purpose')},
                'market': st.get('market'), 'flags': st.get('flags', [])}

    def list_handoffs(self, status=None):
        out = []
        for n, h in enumerate(self.deps.db.thread_handoffs(self.thread_for, status)):
            w = h.pop('whatsapp'); h['whatsapp_masked'] = (w[:4] + '***' + w[-3:]) if len(w) > 8 else '***'
            h['consent'] = self.deps.db.has_consent(w)
            if n < 60 and not w.startswith('web:'): h['traveler'] = self._traveler_view(h['thread_id'])
            out.append(h)
        return out

    def operators(self):
        return [{'id': o.id, 'name': o.name, 'countries': o.countries, 'license_no': o.license_no, 'license_expires': o.license_expires,
                 'active': o.active, 'sample': o.sample} for o in self.deps.operators.operators]

    # ------------------------------------------------------------ designer quotes: save, render, send, audit
    def _vault(self): return self.deps.workflow.vault

    def _handoff_rows(self, thread_id, open_only=False):
        rows = [h for h in self.deps.db.thread_handoffs(self.thread_for) if h['thread_id'] == thread_id and (not open_only or h['status'] != 'Resolved')]
        if not rows: raise NotFound('no handoff for this thread')
        return rows

    def _quote_full(self, meta):
        data = self._vault().get(meta['vault_ref'])
        return {**{k: v for k, v in meta.items() if k != 'vault_ref'}, 'quote': data, 'totals': Q.compute_totals(data)}

    def quote_save(self, thread_id, quote, actor, quote_id=None):
        rows = self._handoff_rows(thread_id)
        existing = self.store.quote_get(quote_id) if quote_id else None
        if quote_id and (not existing or existing['thread_id'] != thread_id): raise NotFound('unknown quote')
        versions = self.store.quote_list(thread_id)
        version = existing['version'] if existing and existing['status'] == 'draft' else (versions[0]['version'] + 1 if versions else 1)
        ref = f"LAWI-{rows[0]['id']}-{version}"
        try: data = Q.normalize_quote({**quote, 'ref': ref, 'designer_name': quote.get('designer_name') or actor})
        except Q.QuoteError as e: raise Conflict(f'quote not valid: {e}')
        totals = Q.compute_totals(data); vref = self._vault().put(data)
        if existing and existing['status'] == 'draft':
            old = existing['vault_ref']; self.store.quote_update(quote_id, vref, totals['total'])
            try: self._vault().delete(old)
            except Exception: pass
            qid = quote_id
        else:
            qid = 'q_' + uuid.uuid4().hex[:16]
            self.store.quote_save(qid, thread_id, ref, version, vref, totals['total'], data['currency'], actor)
        self.store.audit_add(actor, 'quote_saved', thread_id, qid, {'version': version, 'total': totals['total'], 'currency': data['currency'], 'commission_pct': data['commission_pct']})
        return self._quote_full(self.store.quote_get(qid))

    def quote_get(self, qid, actor=None):
        m = self.store.quote_get(qid)
        if not m: raise NotFound('unknown quote')
        return self._quote_full(m)

    def quote_list(self, thread_id):
        return [{k: v for k, v in m.items() if k != 'vault_ref'} for m in self.store.quote_list(thread_id)]

    def quote_file(self, qid, kind, actor, download=False):
        full = self.quote_get(qid)
        data = full['quote']
        if kind == 'pdf': blob, mime, ext = Q.render_pdf(data), 'application/pdf', 'pdf'
        elif kind == 'image': blob, mime, ext = Q.render_image(data), 'image/png', 'png'
        else: raise NotFound('unknown format')
        if download: self.store.audit_add(actor, 'quote_downloaded', full['thread_id'], qid, {'format': kind})
        return blob, mime, f"Lawi-Travel-Quote-{full['ref']}.{ext}"

    def _send_media(self, thread_id, phone, kind, blob, filename, caption):
        """Returns True when WhatsApp accepted it. Never raises for a closed window or a send error: it alerts the team."""
        try:
            (self.wa.send_document if kind == 'pdf' else self.wa.send_image)(phone, blob, filename, caption)
            return True
        except WindowClosed:
            if self.settings.reopen_template:
                try: self.wa.send_template(phone, self.settings.reopen_template)
                except SendError: pass
            self._delivery_failed(thread_id, 'window_closed')
        except SendError:
            self._delivery_failed(thread_id, 'send_error')
        return False

    def quote_send(self, qid, kind, actor, message=None, confirm_no_consent=False):
        full = self.quote_get(qid); thread_id = full['thread_id']
        rows = self._handoff_rows(thread_id); phone = rows[0]['whatsapp']
        if not phone.startswith('+'): raise Conflict('this handoff came from web chat and has no WhatsApp number: ask the traveler to continue on WhatsApp')
        if not self.deps.db.has_consent(phone):
            if not confirm_no_consent: raise Conflict('no recorded consent from this traveler: confirm to send anyway (the override is logged)')
            self.store.audit_add(actor, 'consent_override', thread_id, qid, {})
        blob, _, filename = self.quote_file(qid, kind, actor)
        with self.store.lock(thread_id):
            ok = self._send_media(thread_id, phone, kind, blob, filename, (message or 'Your personalised Lawi Travel quote')[:1000])
        self.store.audit_add(actor, 'quote_sent' if ok else 'quote_send_failed', thread_id, qid, {'format': kind, 'total': full['totals']['total']})
        if ok: self.store.quote_mark_sent(qid, kind)
        return {'delivered': ok, 'status': 'sent' if ok else 'not_delivered', 'quote': {k: v for k, v in self.store.quote_get(qid).items() if k != 'vault_ref'}}

    def audit(self, thread_id=None): return self.store.audit_list(thread_id)

    def resolve_v8(self, thread_id, actor, quote_id=None, whatsapp_message=None, quote_summary='', partner_quote_url=''):
        """Spec contract: designer_name, status, partner_quote_url, quote_summary, whatsapp_message. A quote that was sent through
        quote_send counts as the resolution; or send a message here. The bot is un-paused only when something reached the traveler."""
        rows = self._handoff_rows(thread_id, open_only=True); phone = rows[0]['whatsapp']
        if quote_id:
            m = self.store.quote_get(quote_id)
            if not m or m['thread_id'] != thread_id: raise NotFound('unknown quote')
            if m['status'] != 'sent': raise Conflict('send the quote to the traveler before resolving')
        elif not whatsapp_message:
            raise Conflict('resolve with a sent quote (quote_id) or a message to the traveler')
        if whatsapp_message:
            if not phone.startswith('+'): raise Conflict('no WhatsApp number for this handoff')
            with self.store.lock(thread_id):
                if not self._send(phone, thread_id, whatsapp_message[:1000]): return {'status': 'not_delivered', 'delivered': False}
        for h in rows: self.deps.db.set_handoff(h['id'], 'Resolved', actor)
        self.store.release('human_active', thread_id); self.store.release('consent_pending', thread_id); self.store.queue_close(thread_id)
        self.store.audit_add(actor, 'handoff_resolved', thread_id, quote_id or '', {'summary': (quote_summary or '')[:300], 'has_url': bool(partner_quote_url)})
        log.info('event=handoff_resolved_v8 thread=%s', thread_id[:11])
        return {'status': 'resolved', 'delivered': True}

    def resolve_quote_handoff(self, thread_id, quote, traveler_name='', owner=None):
        """Designer finished: send the branded PDF quote on WhatsApp, mark the handoff resolved, un-pause the bot."""
        rows = [h for h in self.deps.db.thread_handoffs(self.thread_for) if h['thread_id'] == thread_id and h['status'] != 'Resolved']
        if not rows: raise NotFound('no open handoff for this thread')
        phone = rows[0]['whatsapp']
        ref = f"LAWI-{rows[0]['id']}"
        try: pdf = render_quote_pdf(quote, traveler_name or 'Traveler', ref)
        except QuoteError as e: raise Conflict(f'quote not valid: {e}')
        delivered = False
        if phone.startswith('+'):
            with self.store.lock(thread_id):
                try:
                    self.wa.send_document(phone, pdf, f'Lawi-Travel-Quote-{ref}.pdf', 'Your personalised Lawi Travel quote')
                    delivered = True
                except WindowClosed:
                    if self.settings.reopen_template:
                        try: self.wa.send_template(phone, self.settings.reopen_template)
                        except SendError: pass
                    self._delivery_failed(thread_id, 'window_closed')
                except SendError:
                    self._delivery_failed(thread_id, 'send_error')
        if not delivered:                      # nothing was sent: keep the handoff open so no quote is lost
            return {'status': 'not_delivered', 'delivered': False}
        for h in rows: self.deps.db.set_handoff(h['id'], 'Resolved', owner)
        self.store.release('human_active', thread_id); self.store.release('consent_pending', thread_id)
        self.store.queue_close(thread_id)
        log.info('event=quote_sent thread=%s', thread_id[:11])
        return {'status': 'resolved', 'delivered': True}

    def _while_waiting(self, thread_id, app, m, pending):
        """The graph is paused for a person (or a form or payment). Do not feed it more input."""
        kind = pending['type']
        if kind in ('designer_review', 'handoff'):
            clean, _ = redact_pii(m.text)
            self.store.queue_add_waiting(thread_id, clean[:500])
            body = MSG_WAITING[kind]
        elif kind == 'traveler_form':
            body = f"I'm waiting for your traveler details. Your secure link: {self._form_url(thread_id, pending['booking_id'])}"
        elif kind == 'await_payment':
            body = f"Your secure payment link is still open: {pending['payment_url']}"
        else:
            body = MSG_WAITING['handoff']
        self._send(m.sender, thread_id, body)
        return 'waiting'

    def _sync_pending(self, thread_id, app):
        """After every run: queue human work, send form and payment links, close finished items."""
        p = app.pending()
        if not p:
            self.store.queue_close(thread_id); return
        st, kind = app.state, p['type']
        phone = st.get('phone')
        summary = {'market': st.get('market'), 'mode': self.settings.mode, 'flags': list(p.get('flags') or p.get('review_flags') or [])}
        if kind in ('designer_review', 'handoff'):
            if self.store.queue_open(thread_id, kind, summary):
                self.notifier.alert(thread_id, kind, summary)
                log.info('event=queue_opened thread=%s kind=%s', thread_id[:11], kind)
        elif kind == 'traveler_form':
            self.store.queue_close(thread_id)
            if self.store.claim('form_link', p['booking_id'], thread_id):
                self._send(phone, thread_id, 'Please complete the secure traveler form here (never send passport details in chat): '
                           + self._form_url(thread_id, p['booking_id']))
        elif kind == 'await_payment':
            self.store.queue_close(thread_id)
            rec = self.deps.workflow.store.get(p['booking_id'])
            if rec and rec.get('payment') and self.store.claim('payment_link', rec['payment']['link_id'], thread_id):
                self._send(phone, thread_id, f"Here is your secure payment link for the deposit: {p['payment_url']}")

    # ------------------------------------------------------------ resuming the graph
    def _resume(self, thread_id, expect, value):
        with self.store.lock(thread_id):
            app = self._app(thread_id); p = app.pending()
            if not p or p['type'] not in expect:
                raise Conflict('thread is not waiting for: ' + '/'.join(expect))
            before = len(app.state.get('messages', []))
            app.resume(value)
            phone = app.state.get('phone')
            if phone: self._deliver(phone, thread_id, self._new_ai(app, before))
            self._sync_pending(thread_id, app)
            return app

    def designer_decide(self, thread_id, decision):
        app = self._resume(thread_id, ('designer_review',), decision)
        log.info('event=designer_decision thread=%s approved=%s', thread_id[:11], decision['designer_approved'])
        return {'status': 'ok', 'next': (app.pending() or {}).get('type')}

    def resolve_handoff(self, thread_id, resolved):
        app = self._resume(thread_id, ('handoff',), {'resolved': resolved})
        log.info('event=handoff_resolved thread=%s resolved=%s', thread_id[:11], resolved)
        return {'status': 'ok', 'next': (app.pending() or {}).get('type')}

    def human_reply(self, thread_id, text):
        with self.store.lock(thread_id):
            phone = self._app(thread_id).state.get('phone')
            if not phone: raise NotFound('unknown thread')
            ok = self._send(phone, thread_id, text)
        log.info('event=human_reply thread=%s delivered=%s', thread_id[:11], ok)
        return {'delivered': ok}

    # ------------------------------------------------------------ forms and payments (full mode)
    def form_info(self, token):
        t = read_token(self.settings.form_secret, token)
        rec = self.deps.workflow.store.get(t['booking_id'])
        if not rec: raise NotFound('unknown booking')
        return {'travelers_expected': rec['pax'], 'already_submitted': self.store.lookup('form_used', t['booking_id']) is not None}

    def submit_form(self, token, form_dict):
        t = read_token(self.settings.form_secret, token)
        thread_id, bid = t['thread_id'], t['booking_id']
        if not self.store.claim('form_used', bid, thread_id):
            raise Conflict('this form was already submitted')
        try:
            with self.store.lock(thread_id):
                app = self._app(thread_id); p = app.pending()
                if not p or p['type'] != 'traveler_form' or p.get('booking_id') != bid:
                    raise Conflict('this booking is not waiting for traveler details')
                ref = self.deps.workflow.vault.put(form_dict)        # documents go to the vault, never into graph state
                before = len(app.state.get('messages', []))
                app.resume({'vault_ref': ref})
                phone = app.state.get('phone')
                if phone: self._deliver(phone, thread_id, self._new_ai(app, before))
                self._sync_pending(thread_id, app)
                p2 = app.pending()
            if p2 and p2['type'] == 'traveler_form':                  # validation failed: allow a corrected resubmission
                self.store.release('form_used', bid)
                return {'ok': False, 'errors': self.deps.workflow.store.get(bid)['form_errors']}
            return {'ok': True}
        except Exception:
            self.store.release('form_used', bid)
            raise

    def payment_webhook(self, raw: bytes, signature: str):
        if not self.payment_verifier(raw, signature):
            raise Unauthorized('bad signature')
        link_id = json.loads(raw).get('link_id')
        thread_id = self.store.lookup('payment_link', link_id)
        if not thread_id: raise NotFound('unknown payment link')
        with self.store.lock(thread_id):
            app = self._app(thread_id); p = app.pending()
            if not p or p['type'] != 'await_payment':
                return 'already_processed'                            # replayed webhook
            before = len(app.state.get('messages', []))
            app.resume({'payload': raw.decode(), 'signature': signature})
            phone = app.state.get('phone')
            if phone: self._deliver(phone, thread_id, self._new_ai(app, before))
            self._sync_pending(thread_id, app)
        log.info('event=payment_webhook thread=%s', thread_id[:11])
        return 'processed'

    # ------------------------------------------------------------ website: /api/chat and /api/leads
    def web_session_key(self, session_id):
        return thread_id_for('web:' + session_id, 0, self.pepper)

    def web_chat(self, session_id, message, persona=None, client_key=''):
        """One turn of the website chat. The session id is hashed before it is used as a key."""
        if self.web_limiter.check(client_key or session_id) != 'ok':
            return {'replies': [{'text': MSG_RATE}], 'persona': persona_key(persona) or 'kito', 'handoff': False, 'limited': True}
        res = self.web_graph.invoke({'message': message, 'persona': persona_key(persona) or '', 'market': ''})
        return {'replies': res.get('replies', []), 'persona': res.get('persona') or persona_key(persona) or 'kito',
                'handoff': bool(res.get('handoff')), 'blocked': res.get('blocked') or None}

    def web_lead(self, lead, consent, client_key=''):
        """The website contact form. Stored only when consent is exactly True."""
        if self.web_limiter.check('lead:' + client_key) != 'ok': raise Conflict('too many submissions: please try again in a minute')
        lid = self.deps.db.save_lead(lead, consent=consent)
        self.notifier.alert('web-lead-' + str(lid), 'web_lead', {'flags': []})
        return {'ok': True, 'id': lid}

    def flight_estimate(self, origin, dest, depart, ret):
        r = self.flight.client.prices(origin, dest, depart, ret) if self.flight else None
        best = r[0] if r else None
        from ..flight import affiliate_url, FTC_DISCLOSURE
        url = affiliate_url(origin, dest, depart, ret, self.flight.marker if self.flight else '', link=best and best.get('link'))
        return {'origin': origin, 'destination': dest, 'prices': r or [], 'price_note': (
            'Indicative: cached from recent searches, can change before you book.' if r else 'No live price available. The link shows current options.'),
            'affiliate_url': url, 'disclosure': FTC_DISCLOSURE}

    def health(self):
        db = self.deps.db.health()
        return {'status': 'ok' if db['ok'] else 'degraded', 'mode': self.settings.mode,
                'database': 'ok' if db['ok'] else 'down', 'whatsapp': 'configured' if (self.settings.wa_token and self.settings.wa_phone_number_id) or self.settings.dev else 'not_configured',
                'langgraph': 'ok' if self.graph is not None and self.web_graph is not None else 'down'}

    # ------------------------------------------------------------ admin views
    def queue(self):
        out = []
        for item in self.store.queue_list():
            item = dict(item); item['key'] = item['thread_id']; item['thread_id'] = item['thread_id'].split('~')[0]
            out.append(item)
        return out

    def thread_detail(self, thread_id):
        app = self._app(thread_id); st = app.state
        if not st: raise NotFound('unknown thread')
        item = self.store.queue_get(thread_id)
        pend = app.pending()
        if pend and pend['type'] == 'designer_review':
            it = pend['itinerary']
            pend = dict(pend, itinerary={'title': it['title'], 'tier': it['tier'], 'days': [
                {'day': d['day'], 'location': d['location'], 'stay': (d['stay'] or {}).get('name'), 'activities': d['activities'],
                 'legs': [f"{l['mode']} {l['from']}->{l['to']} {l['hours']}h" for l in d['legs']]} for d in it['days']]})
        recent = [{'role': m.type, 'text': m.content} for m in st.get('messages', [])[-12:]]
        phone = st.get('phone') or ''
        extra = {'traveler': self._traveler_view(thread_id), 'consent': bool(phone) and self.deps.db.has_consent(phone),
                 'transcript': [{'role': 'traveler' if m.type == 'human' else 'ai', 'text': m.content} for m in st.get('messages', [])[-80:]]}
        return {**extra, 'thread_id': thread_id, 'market': st.get('market'), 'mode': self.settings.mode, 'flags': st.get('flags', []),
                'pending': pend, 'referral': st.get('referral'), 'recent_messages': recent,
                'waiting_messages': ((item or {}).get('summary') or {}).get('waiting_messages', [])}

    def leads(self, status=None):
        return self.store.lead_list(status)

    def retry_lead(self, lead_id):
        rec = self.store.lead_get(lead_id)
        if not rec: raise NotFound('unknown lead')
        op = self.deps.operators.get(rec['operator_id'])
        if not op: raise NotFound('operator no longer in the registry')
        ok = self.lead_inner.send(op, rec['lead'])
        self.store.lead_set_status(lead_id, 'sent' if ok else 'failed')
        return {'status': 'sent' if ok else 'failed'}
