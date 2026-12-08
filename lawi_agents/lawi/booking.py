"""Deterministic booking workflow. Code, not a model, places holds, creates payment links,
verifies webhooks and confirms with suppliers. Every state-changing call carries an
idempotency key; any failure triggers saga compensation (release holds, refund)."""
import json
from datetime import date, timedelta
from .flags import BLOCKING
from .pricing import quote_is_valid
from .mock.payments import PaymentSandbox
from .mock.supplier import SupplierError
from .booking_store import MemoryBookingStore, MemoryVault


class GateError(Exception):
    def __init__(self, reasons):
        super().__init__('; '.join(reasons)); self.reasons = reasons


def check_gates(quote, approval, flags, today=None):
    """All preconditions for starting a booking. The supervisor enforces the same rule."""
    reasons = []
    approval = approval or {}
    if not quote: return ['no_quote']
    if not approval.get('designer_approved'): reasons.append('designer_not_approved')
    if not (approval.get('traveler_confirmed') and approval.get('traveler_confirmed_at')):
        reasons.append('traveler_not_confirmed')
    if approval.get('quote_id') != quote.get('id'): reasons.append('approval_is_for_a_different_quote')
    if not quote_is_valid(quote, today): reasons.append('quote_invalid_or_expired')
    blocked = sorted(set(flags or []) & BLOCKING)
    if blocked: reasons.append(f'open_blocking_flags:{blocked}')
    if 'high_value_requires_senior_approval' in quote['internal']['flags'] and not approval.get('senior_approved'):
        reasons.append('senior_approval_required')
    return reasons


class BookingWorkflow:
    def __init__(self, supplier, payments, store=None, vault=None, enabled=True):
        self.supplier, self.payments = supplier, payments
        self.enabled = enabled            # False in referral mode: no holds, no payments, ever
        self.store = store if store is not None else MemoryBookingStore()
        self.vault = vault if vault is not None else MemoryVault()

    # convenience views used by tests with the in-memory backends
    @property
    def bookings(self):
        return self.store.data

    @property
    def _secure(self):
        return self.vault.data

    # ---- step 1: gates + holds ----
    def start(self, quote, approval, flags, idempotency_key, travel_start=None, today=None):
        if not self.enabled:
            raise GateError(['booking_disabled_in_referral_mode'])
        with self.store.lock(idempotency_key):
            existing = self.store.by_key(idempotency_key)
            if existing:
                rec = self.store.get(existing)
                if rec['status'] != 'created':
                    return rec                                         # never double-book
                return self._place_holds(rec, quote)                   # crashed mid-holds: finish (holds are idempotent)
            reasons = check_gates(quote, approval, flags, today)
            if reasons: raise GateError(reasons)
            bid = 'B-' + idempotency_key[-8:]
            rec = {'id': bid, 'key': idempotency_key, 'quote_id': quote['id'], 'status': 'created',
                   'currency': quote['currency'], 'pax': quote['pax'], 'deposit': quote['payment_schedule'][0]['amount'],
                   'travel_start': travel_start, 'holds': [], 'payment': None, 'vouchers': [],
                   'events': [], 'escalate': False, 'form_errors': [], 'traveler_data_ref': None}
            self.store.put(rec)
            return self._place_holds(rec, quote)

    def _place_holds(self, rec, quote):
        done = {h['ref'] for h in rec['holds']}
        try:
            for ref in quote['internal']['supplier_refs']:
                if ref.startswith('route:') or ref in done:       # transfers are confirmed with the operator after payment
                    continue
                hold = self.supplier.create_hold(ref, quote['id'], f"{rec['key']}:{ref}")
                rec['holds'].append({'hold_id': hold['hold_id'], 'ref': ref}); rec['events'].append(f'hold:{ref}')
                self.store.put(rec)                                    # persist each hold as it is placed
        except SupplierError as e:
            return self._compensate(rec, f'hold_failed: {e}')
        rec['status'] = 'awaiting_traveler_data'
        self.store.put(rec)
        return rec

    # ---- step 2: traveler data through a secure form (never chat) ----
    def submit_traveler_data(self, bid, data):
        """data is {'vault_ref': ...} in production (the secure form writes to the vault and the
        graph only ever sees the ref). Inline data is accepted for development: it goes into the
        vault, but it HAS passed through graph state, so it is flagged."""
        with self.store.lock(bid):
            rec = self.store.get(bid)
            if rec['status'] != 'awaiting_traveler_data':
                return rec                                             # idempotent
            if 'vault_ref' in data:
                ref, payload = data['vault_ref'], self.vault.get(data['vault_ref'])
            else:
                payload = data; ref = self.vault.put(data); rec['events'].append('inline_traveler_data_seen_by_graph')
            errors = []
            travelers = payload.get('travelers', [])
            if len(travelers) != rec['pax']: errors.append(f"expected {rec['pax']} travelers, got {len(travelers)}")
            for i, t in enumerate(travelers, 1):
                for k in ('full_name', 'nationality', 'passport_expiry'):
                    if not t.get(k): errors.append(f'traveler {i}: missing {k}')
                if t.get('passport_expiry') and rec['travel_start']:
                    need = date.fromisoformat(rec['travel_start']) + timedelta(days=180)
                    if date.fromisoformat(t['passport_expiry']) < need:
                        errors.append(f'traveler {i}: passport must be valid 6 months after travel start')
            rec['form_errors'] = errors
            if errors:
                self.store.put(rec); return rec
            rec['traveler_data_ref'] = ref
            rec['events'].append('traveler_data_received')
            link = self.payments.create_payment_link(bid, rec['deposit'], rec['currency'], f"{rec['key']}:deposit")
            rec['payment'] = {'link_id': link['link_id'], 'url': link['url'], 'amount': link['amount'], 'status': 'open'}
            rec['status'] = 'awaiting_payment'
            self.store.put(rec)
            return rec

    # ---- step 3: payment webhook -> confirm ----
    def handle_payment_webhook(self, bid, payload, signature):
        with self.store.lock(bid):
            rec = self.store.get(bid)
            if not PaymentSandbox.verify_webhook(payload, signature):
                rec['events'].append('webhook_rejected_bad_signature'); self.store.put(rec)
                raise ValueError('bad webhook signature')
            if rec['status'] in ('confirmed', 'failed_compensated'):
                return rec                                             # replayed or concurrent webhook: no double effects
            body = json.loads(payload)
            if body['link_id'] != rec['payment']['link_id']:
                raise ValueError('webhook for a different payment link')
            if body['status'] != 'paid' or float(body['amount']) < rec['deposit']:
                return self._compensate(rec, 'payment_failed')
            rec['payment']['status'] = 'paid'; rec['status'] = 'confirming'
            self.store.put(rec)                                        # persisted BEFORE confirming with suppliers
            try:
                for h in rec['holds']:
                    v = self.supplier.confirm_hold(h['hold_id'])
                    rec['vouchers'].append({'ref': h['ref'], 'voucher_id': v['voucher_id']})
            except SupplierError as e:
                return self._compensate(rec, f'confirm_failed: {e}', refund=True)
            rec['status'] = 'confirmed'; rec['events'].append('vouchers_ready')
            self.store.put(rec)
            return rec

    # ---- saga compensation ----
    def _compensate(self, rec, reason, refund=False):
        for h in rec['holds']:
            self.supplier.cancel_hold(h['hold_id'])
        if (refund or (rec['payment'] and rec['payment']['status'] == 'paid')) and rec['payment']:
            self.payments.refund(rec['payment']['link_id']); rec['payment']['status'] = 'refunded'
        rec['status'] = 'failed_compensated'; rec['escalate'] = True
        rec['events'].append(f'compensated:{reason}'); rec['failure_reason'] = reason
        self.store.put(rec)
        return rec


def booking_message(rec):
    """Traveler-facing wording the booking agent may use. Links come only from tool results."""
    s = rec['status']
    if s == 'awaiting_traveler_data':
        return 'Your options are on hold. Please complete the secure traveler form (it is never collected in chat).'
    if s == 'awaiting_payment':
        return f"Thank you. Here is your secure payment link for the deposit: {rec['payment']['url']}"
    if s == 'confirmed':
        return 'Your trip is confirmed and your vouchers are on the way.'
    if s == 'failed_compensated':
        return 'Something went wrong, so I have released everything and a person is looking into it now. You have not been charged for anything unconfirmed.'
    return 'Working on your booking.'
