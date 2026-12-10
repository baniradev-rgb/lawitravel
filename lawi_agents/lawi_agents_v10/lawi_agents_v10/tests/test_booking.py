"""Step 6: deterministic booking workflow with the payment sandbox."""
import pytest
from datetime import date
from lawi.booking import BookingWorkflow, GateError, check_gates, booking_message
from lawi.mock.payments import PaymentSandbox
from lawi.mock.supplier import SupplierMock
from lawi.pricing import build_quote
from lawi.research import run_research
from lawi.planner import plan
from lawi.kb import KnowledgeBase
from .helpers import brief_a

TODAY = date(2026, 12, 2)
KEY = 'thread-1:Q-key-0001'

def setup(**sup_kw):
    sup = SupplierMock(**sup_kw); kb = KnowledgeBase(); b = brief_a()
    r = run_research(b, 'A', sup, kb); it = plan(b, 'A', r, sup, kb)['selected']
    q = build_quote(it, b, 'A', 'USD', '2026-12-02', sup, r, TODAY)
    pay = PaymentSandbox(); wf = BookingWorkflow(sup, pay)
    approval = {'designer_approved': True, 'traveler_confirmed': True,
                'traveler_confirmed_at': '2026-12-02T10:00:00', 'quote_id': q['id']}
    return sup, pay, wf, q, approval, b

def forms(n=2, expiry='2030-01-01'):
    return {'travelers': [{'full_name': f'T{i}', 'nationality': 'US', 'passport_expiry': expiry} for i in range(n)]}

def test_happy_path_holds_form_payment_confirmation():
    sup, pay, wf, q, ap, b = setup()
    rec = wf.start(q, ap, [], KEY, b['start_date'], TODAY)
    assert rec['status'] == 'awaiting_traveler_data' and rec['holds']
    rec = wf.submit_traveler_data(rec['id'], forms())
    assert rec['status'] == 'awaiting_payment' and rec['payment']['amount'] == q['payment_schedule'][0]['amount']
    payload, sig = pay.simulate_webhook(rec['payment']['link_id'], 'paid')
    rec = wf.handle_payment_webhook(rec['id'], payload, sig)
    assert rec['status'] == 'confirmed' and len(rec['vouchers']) == len(rec['holds'])
    assert all(h['status'] == 'confirmed' for h in sup.holds.values())
    assert 'confirmed' in booking_message(rec)

@pytest.mark.parametrize('patch,reason', [
    (dict(designer_approved=False), 'designer_not_approved'),
    (dict(traveler_confirmed=False), 'traveler_not_confirmed'),
    (dict(traveler_confirmed_at=None), 'traveler_not_confirmed'),
    (dict(quote_id='Q-other'), 'approval_is_for_a_different_quote')])
def test_gates_block_booking(patch, reason):
    sup, pay, wf, q, ap, b = setup(); ap.update(patch)
    with pytest.raises(GateError) as e: wf.start(q, ap, [], KEY, b['start_date'], TODAY)
    assert reason in e.value.reasons and not sup.holds           # nothing was held

def test_expired_quote_and_blocking_flag_and_missing_quote_block_booking():
    sup, pay, wf, q, ap, b = setup()
    assert 'quote_invalid_or_expired' in check_gates(q, ap, [], date(2026, 12, 20))
    assert any('open_blocking_flags' in r for r in check_gates(q, ap, ['complaint'], TODAY))
    assert check_gates(None, ap, [], TODAY) == ['no_quote']
    q['status'] = 'needs_review'
    assert 'quote_invalid_or_expired' in check_gates(q, ap, [], TODAY)

def test_review_flags_do_not_block_but_senior_approval_does_when_required():
    sup, pay, wf, q, ap, b = setup()
    assert check_gates(q, ap, ['health', 'visa_review'], TODAY) == []
    q['internal']['flags'].append('high_value_requires_senior_approval')
    assert 'senior_approval_required' in check_gates(q, ap, [], TODAY)
    ap['senior_approved'] = True; assert check_gates(q, ap, [], TODAY) == []

def test_idempotent_start_never_double_books():
    sup, pay, wf, q, ap, b = setup()
    r1 = wf.start(q, ap, [], KEY, b['start_date'], TODAY); n = len(sup.holds)
    r2 = wf.start(q, ap, [], KEY, b['start_date'], TODAY)
    assert r1['id'] == r2['id'] and len(sup.holds) == n

def test_hold_failure_releases_earlier_holds_and_escalates():
    sup, pay, wf, q, ap, b = setup(fail_hold_on={'MARA-C2'})
    rec = wf.start(q, ap, [], KEY, b['start_date'], TODAY)
    assert rec['status'] == 'failed_compensated' and rec['escalate']
    assert sup.holds and all(h['status'] == 'cancelled' for h in sup.holds.values())
    assert 'not been charged' in booking_message(rec)

def test_failed_payment_releases_holds():
    sup, pay, wf, q, ap, b = setup()
    rec = wf.start(q, ap, [], KEY, b['start_date'], TODAY); rec = wf.submit_traveler_data(rec['id'], forms())
    payload, sig = pay.simulate_webhook(rec['payment']['link_id'], 'failed')
    rec = wf.handle_payment_webhook(rec['id'], payload, sig)
    assert rec['status'] == 'failed_compensated' and rec['escalate']
    assert all(h['status'] == 'cancelled' for h in sup.holds.values()) and not pay.refunds

def test_confirmation_failure_after_payment_refunds_and_cancels():
    sup, pay, wf, q, ap, b = setup(fail_confirm_on={'LKP-C2'})
    rec = wf.start(q, ap, [], KEY, b['start_date'], TODAY); rec = wf.submit_traveler_data(rec['id'], forms())
    payload, sig = pay.simulate_webhook(rec['payment']['link_id'], 'paid')
    rec = wf.handle_payment_webhook(rec['id'], payload, sig)
    assert rec['status'] == 'failed_compensated' and pay.refunds == [rec['payment']['link_id']]
    assert all(h['status'] == 'cancelled' for h in sup.holds.values())

def test_bad_webhook_signature_is_rejected_and_changes_nothing():
    sup, pay, wf, q, ap, b = setup()
    rec = wf.start(q, ap, [], KEY, b['start_date'], TODAY); rec = wf.submit_traveler_data(rec['id'], forms())
    payload, _ = pay.simulate_webhook(rec['payment']['link_id'], 'paid')
    with pytest.raises(ValueError): wf.handle_payment_webhook(rec['id'], payload, 'forged')
    assert wf.bookings[rec['id']]['status'] == 'awaiting_payment'

def test_underpayment_is_not_accepted():
    sup, pay, wf, q, ap, b = setup()
    rec = wf.start(q, ap, [], KEY, b['start_date'], TODAY); rec = wf.submit_traveler_data(rec['id'], forms())
    payload, sig = pay.simulate_webhook(rec['payment']['link_id'], 'paid', amount=1.0)
    assert wf.handle_payment_webhook(rec['id'], payload, sig)['status'] == 'failed_compensated'

def test_replayed_webhook_has_no_second_effect():
    sup, pay, wf, q, ap, b = setup()
    rec = wf.start(q, ap, [], KEY, b['start_date'], TODAY); rec = wf.submit_traveler_data(rec['id'], forms())
    payload, sig = pay.simulate_webhook(rec['payment']['link_id'], 'paid')
    wf.handle_payment_webhook(rec['id'], payload, sig); v = list(wf.bookings[rec['id']]['vouchers'])
    assert wf.handle_payment_webhook(rec['id'], payload, sig)['vouchers'] == v

def test_traveler_form_validation_and_passport_validity():
    sup, pay, wf, q, ap, b = setup()
    rec = wf.start(q, ap, [], KEY, b['start_date'], TODAY)
    rec = wf.submit_traveler_data(rec['id'], forms(n=1))
    assert rec['status'] == 'awaiting_traveler_data' and 'expected 2' in rec['form_errors'][0]
    rec = wf.submit_traveler_data(rec['id'], forms(expiry='2026-09-01'))
    assert any('6 months' in e for e in rec['form_errors']) and rec['payment'] is None

def test_traveler_document_data_never_enters_the_booking_record():
    sup, pay, wf, q, ap, b = setup()
    rec = wf.start(q, ap, [], KEY, b['start_date'], TODAY)
    d = forms(); d['travelers'][0]['passport_number'] = 'X1234567'
    rec = wf.submit_traveler_data(rec['id'], d)
    assert 'X1234567' not in str(wf.bookings) and 'X1234567' in str(wf._secure)

def test_payment_link_is_idempotent():
    pay = PaymentSandbox()
    a = pay.create_payment_link('B-1', 100, 'USD', 'k1'); b = pay.create_payment_link('B-1', 100, 'USD', 'k1')
    assert a['link_id'] == b['link_id'] and len(pay.links) == 1
