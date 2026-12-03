"""Deterministic booking workflow. Code, not a model, places holds, creates payment links,
verifies webhooks and confirms with suppliers. Every state-changing call carries an
idempotency key; any failure triggers saga compensation (release holds, refund)."""
import json
from datetime import date, timedelta
from .flags import BLOCKING
from .pricing import quote_is_valid
from .mock.payments import PaymentSandbox
from .mock.supplier import SupplierError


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
    def __init__(self, supplier, payments, store=None):
        self.supplier, self.payments = supplier, payments
        self.bookings = store if store is not None else {}
        self._by_key, self._secure = {}, {}

    # ---- step 1: gates + holds ----
    def start(self, quote, approval, flags, idempotency_key, travel_start=None, today=None):
        if idempotency_key in self._by_key:
            return self.bookings[self._by_key[idempotency_key]]       # never double-book
        reasons = check_gates(quote, approval, flags, today)
        if reasons: raise GateError(reasons)
        bid = 'B-' + idempotency_key[-8:]
        rec = {'id': bid, 'key': idempotency_key, 'quote_id': quote['id'], 'status': 'created',
               'currency': quote['currency'], 'pax': quote['pax'], 'deposit': quote['payment_schedule'][0]['amount'],
               'travel_start': travel_start, 'holds': [], 'payment': None, 'vouchers': [],
               'events': [], 'escalate': False, 'form_errors': []}
        self.bookings[bid] = rec; self._by_key[idempotency_key] = bid
        try:
            for ref in quote['internal']['supplier_refs']:
                if ref.startswith('route:'):        # transfers are confirmed with the operator after payment
                    continue
                hold = self.supplier.create_hold(ref, quote['id'], f'{idempotency_key}:{ref}')
                rec['holds'].append({'hold_id': hold['hold_id'], 'ref': ref}); rec['events'].append(f'hold:{ref}')
        except SupplierError as e:
            return self._compensate(rec, f'hold_failed: {e}')
        rec['status'] = 'awaiting_traveler_data'
        return rec

    # ---- step 2: traveler data through a secure form (never chat) ----
    def submit_traveler_data(self, bid, data):
        rec = self.bookings[bid]
        errors = []
        travelers = data.get('travelers', [])
        if len(travelers) != rec['pax']: errors.append(f"expected {rec['pax']} travelers, got {len(travelers)}")
        for i, t in enumerate(travelers, 1):
            for k in ('full_name', 'nationality', 'passport_expiry'):
                if not t.get(k): errors.append(f'traveler {i}: missing {k}')
            if t.get('passport_expiry') and rec['travel_start']:
                need = date.fromisoformat(rec['travel_start']) + timedelta(days=180)
                if date.fromisoformat(t['passport_expiry']) < need:
                    errors.append(f'traveler {i}: passport must be valid 6 months after travel start')
        rec['form_errors'] = errors
        if errors: return rec
        self._secure[bid] = data                                     # kept in a secure store, not in the record
        rec['events'].append('traveler_data_received')
        link = self.payments.create_payment_link(bid, rec['deposit'], rec['currency'], f"{rec['key']}:deposit")
        rec['payment'] = {'link_id': link['link_id'], 'url': link['url'], 'amount': link['amount'], 'status': 'open'}
        rec['status'] = 'awaiting_payment'
        return rec

    # ---- step 3: payment webhook -> confirm ----
    def handle_payment_webhook(self, bid, payload, signature):
        rec = self.bookings[bid]
        if not PaymentSandbox.verify_webhook(payload, signature):
            rec['events'].append('webhook_rejected_bad_signature'); raise ValueError('bad webhook signature')
        if rec['status'] in ('confirmed', 'failed_compensated'):
            return rec                                               # replayed webhook: no double effects
        body = json.loads(payload)
        if body['link_id'] != rec['payment']['link_id']:
            raise ValueError('webhook for a different payment link')
        if body['status'] != 'paid' or float(body['amount']) < rec['deposit']:
            return self._compensate(rec, 'payment_failed')
        rec['payment']['status'] = 'paid'; rec['status'] = 'confirming'
        try:
            for h in rec['holds']:
                v = self.supplier.confirm_hold(h['hold_id'])
                rec['vouchers'].append({'ref': h['ref'], 'voucher_id': v['voucher_id']})
        except SupplierError as e:
            return self._compensate(rec, f'confirm_failed: {e}', refund=True)
        rec['status'] = 'confirmed'; rec['events'].append('vouchers_ready')
        return rec

    # ---- saga compensation ----
    def _compensate(self, rec, reason, refund=False):
        for h in rec['holds']:
            self.supplier.cancel_hold(h['hold_id'])
        if (refund or (rec['payment'] and rec['payment']['status'] == 'paid')) and rec['payment']:
            self.payments.refund(rec['payment']['link_id']); rec['payment']['status'] = 'refunded'
        rec['status'] = 'failed_compensated'; rec['escalate'] = True
        rec['events'].append(f'compensated:{reason}'); rec['failure_reason'] = reason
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
