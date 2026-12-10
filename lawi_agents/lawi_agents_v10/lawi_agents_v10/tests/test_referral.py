"""Referral mode (the default, matching the website's promise): Lawi plans, a designer approves,
the traveler consents, and a licensed partner operator confirms prices and takes the booking.
No holds, no payments."""
import copy, pytest
from datetime import date
from lawi.graph import LawiApp, Deps, make_booking_subgraph
from lawi.booking import BookingWorkflow, GateError
from lawi.mock.supplier import SupplierMock
from lawi.mock.payments import PaymentSandbox
from lawi.notify import RecordingLeadSender
from lawi.operators import OperatorRegistry, Operator, RegistryError
from lawi.referral import check_referral_gates, consent_text, SHARED, lead_id_for
from lawi.pricing import public_view, indicative_range
from .test_graph_e2e import run_intake
from .test_intake import ANSWERS_A

TODAY = date(2026, 12, 2)

def ops(*extra):
    base = [Operator('OP-1', 'Operator One', ['KE'], 'LIC-1', '2030-12-31', email='a@example.com', specialties=['migration', 'family']),
            Operator('OP-2', 'Operator Two', ['KE', 'TZ'], 'LIC-2', '2030-12-31', whatsapp='+254700000000', specialties=['beach'])]
    return OperatorRegistry(base + list(extra))

def to_consent_question(app=None, answers=ANSWERS_A):
    app = app or LawiApp(Deps(operators=ops()))
    run_intake(app, answers); assert app.pending()['type'] == 'designer_review'
    app.resume({'designer_approved': True})
    return app

def test_default_mode_is_referral_and_booking_is_switched_off():
    d = Deps()
    assert d.mode == 'referral' and d.workflow.enabled is False
    with pytest.raises(ValueError): Deps(mode='bogus')

def test_designer_sees_estimate_mode_and_operator_preview_and_no_payment_schedule():
    app = LawiApp(Deps(operators=ops())); run_intake(app, ANSWERS_A); p = app.pending()
    assert p['mode'] == 'referral' and p['estimate']['low'] < p['estimate']['high'] and p['operator_preview'] == 'Operator One'
    assert 'payment_schedule' not in p['quote_public'] and 'internal' not in p['quote_public']

def test_traveler_is_asked_for_consent_with_an_estimate_not_a_binding_quote():
    app = to_consent_question()
    msg = app.last_reply()
    est = app.state['quote']['estimate']
    assert f"{est['low']:,.0f} to {est['high']:,.0f}" in msg and 'estimate only' in msg
    assert 'partner operator confirms final prices and availability' in msg
    for _, desc in SHARED: assert desc.split(',')[0] in msg
    assert "won't share medical or health details" in msg and 'Reply YES' in msg
    assert 'deposit' not in msg.lower() and 'payment' not in msg.lower()
    ai = [m for m in app.state['messages'] if m.type == 'ai'][-1]
    assert ai.additional_kwargs['buttons'] == ['Yes, connect me', 'Change something']
    assert app.deps.lead_sender.sent == []                     # nothing shared before YES

def test_yes_connects_with_an_operator_and_never_touches_holds_or_payments():
    app = to_consent_question(); app.say('yes')
    st = app.state
    assert st['referral']['status'] == 'referred' and st['referral']['operator_id'] == 'OP-1'
    assert st['approval']['consent_to_share'] and st['approval']['consent_at'] and st['approval']['consent_fields']
    assert len(app.deps.lead_sender.sent) == 1
    assert not app.deps.supplier.holds and not app.deps.payments.links and st.get('booking') is None
    replies = [m.content for m in st['messages'] if m.type == 'ai']
    assert any('Operator One' in r and 'confirm prices and availability' in r for r in replies)
    assert 'Operator One' in replies[-1] and 'contact you to confirm prices' in replies[-1]     # pre-trip pack, referral wording
    assert 'offline pack' not in replies[-1].lower()

def test_lead_contains_only_consented_fields():
    answers = ANSWERS_A[:10] + ['I have diabetes and take insulin'] + ANSWERS_A[11:]
    app = to_consent_question(answers=answers); app.say('yes')
    lead = app.deps.lead_sender.sent[0]['lead']
    text = str(lead).lower()
    assert lead['name'] == 'Sam Carter' and lead['whatsapp'] == '+14155550100' and lead['adults'] == 2
    assert lead['dates'] == '2026-07-10 to 2026-07-20' and lead['travelling_from'] == 'US'
    for forbidden in ('diabet', 'insulin', 'internal', 'margin', 'net_usd', 'supplier_refs', 'flags', 'health', 'passport_number'):
        assert forbidden not in text, forbidden
    assert 'estimate only' in lead['note'].lower() and lead['lead_id'].startswith('L-')

def test_no_means_no_lead_and_a_human_takes_over():
    app = to_consent_question(); app.say('no')
    assert app.deps.lead_sender.sent == [] and app.pending()['type'] == 'handoff'

def test_designer_rejection_means_nothing_is_shared():
    app = LawiApp(Deps(operators=ops())); run_intake(app, ANSWERS_A)
    app.resume({'designer_approved': False, 'notes': 'value'})
    assert app.pending()['type'] == 'designer_review' and app.deps.lead_sender.sent == []

def test_no_licensed_operator_stops_for_a_human_and_shares_nothing():
    expired = OperatorRegistry([Operator('OP-X', 'Expired Co', ['KE'], 'L', '2020-01-01', email='x@example.com')])
    app = to_consent_question(LawiApp(Deps(operators=expired))); app.say('yes')
    p = app.pending()
    assert p['type'] == 'handoff' and 'no_operator' in p['flags'] and app.deps.lead_sender.sent == []

def test_delivery_failure_is_escalated_then_retried_once_without_duplicates():
    sender = RecordingLeadSender(fail=True)
    app = to_consent_question(LawiApp(Deps(operators=ops(), lead_sender=sender))); app.say('yes')
    p = app.pending(); assert p['type'] == 'handoff' and 'lead_delivery_failed' in p['flags'] and sender.sent == []
    sender.fail = False
    app.resume({'resolved': True})                                    # a person fixed the channel; flow re-runs the referral
    assert app.state['referral']['status'] == 'referred' and len(sender.sent) == 1
    sender.send(ops().get('OP-1'), sender.sent[0]['lead']); assert len(sender.sent) == 1     # lead_id dedupe

def test_referral_gates_each_fail_for_the_right_reason():
    app = to_consent_question(); app.say('yes'); st = app.state
    q, ap = st['quote'], st['approval']
    assert check_referral_gates(q, ap, [], TODAY) == []
    assert 'no_consent_to_share' in check_referral_gates(q, {**ap, 'consent_to_share': False}, [], TODAY)
    assert 'designer_not_approved' in check_referral_gates(q, {**ap, 'designer_approved': False}, [], TODAY)
    assert 'approval_is_for_a_different_quote' in check_referral_gates(q, {**ap, 'quote_id': 'Q-x'}, [], TODAY)
    assert 'estimate_invalid_or_expired' in check_referral_gates(q, ap, [], date(2026, 12, 30))
    assert any('blocking' in r for r in check_referral_gates(q, ap, ['complaint'], TODAY))
    assert check_referral_gates(None, ap, [], TODAY) == ['no_quote']

def test_booking_cannot_run_in_referral_mode_by_any_route():
    d = Deps()
    with pytest.raises(GateError) as e:
        d.workflow.start({'id': 'Q', 'internal': {'flags': [], 'supplier_refs': []}, 'payment_schedule': [{'amount': 1}], 'currency': 'USD', 'pax': 1,
                          'status': 'valid', 'expires_at': '2030-01-01'}, {}, [], 'key-0000-0000-0001')
    assert e.value.reasons == ['booking_disabled_in_referral_mode']
    out = make_booking_subgraph(d).invoke({'quote': {'id': 'Q'}, 'approval': {}, 'trip_brief': {}, 'flags': []})
    assert out['booking']['status'] == 'blocked' and 'gate_failed' in out['flags']
    assert not d.supplier.holds and not d.payments.links

def test_concierge_still_works_after_referral_and_escalates_emergencies():
    app = to_consent_question(); app.say('yes')
    app.say('My husband is bleeding and we need help!')
    p = app.pending(); assert p['type'] == 'handoff' and 'emergency' in p['flags']

def test_a_second_yes_never_sends_a_second_lead():
    app = to_consent_question(); app.say('yes'); app.say('yes please')
    assert len(app.deps.lead_sender.sent) == 1

# ---------------------------------------------------------------- building blocks
def test_estimate_range_and_public_view_in_referral_mode():
    q = {'per_person': 1000.0, 'payment_schedule': [1], 'internal': {'margin': 0.3}, 'total': 2000.0}
    assert indicative_range(q, 0.1) == {'low': 900.0, 'high': 1100.0, 'band': 0.1}
    assert 'payment_schedule' not in public_view(q, referral=True) and 'payment_schedule' in public_view(q)

def test_operator_choice_specialty_licence_country_and_stable_tiebreak():
    reg = ops(); b = {'interests': ['beach', 'culture'], 'traveler_type': ''}
    assert reg.choose(b, ['KE'], TODAY, 'seed').id == 'OP-2'                       # specialty match
    assert reg.choose({'interests': ['migration']}, ['KE'], TODAY, 's').id == 'OP-1'
    assert reg.choose({'interests': ['x']}, ['TZ'], TODAY, 's').id == 'OP-2'       # only OP-2 covers TZ
    assert reg.choose({'interests': ['x']}, ['UG'], TODAY, 's') is None
    assert reg.choose({'interests': ['x']}, ['KE'], TODAY, 'same') == reg.choose({'interests': ['x']}, ['KE'], TODAY, 'same')
    assert reg.choose({'interests': ['x']}, ['KE'], date(2031, 1, 1), 's') is None  # licences expired

def test_registry_validation_blocks_sample_operators_in_production():
    from lawi.operators import default_registry
    reg = default_registry()
    reg.validate(production=False, today=TODAY)
    with pytest.raises(RegistryError, match='sample operator in production'): reg.validate(production=True, today=TODAY)
    with pytest.raises(RegistryError, match='needs an email or WhatsApp'):
        OperatorRegistry([Operator('O', 'N', ['KE'], 'L', '2030-01-01')]).validate(False, TODAY)

def test_lead_ids_are_stable_and_do_not_contain_the_phone_number():
    a = lead_id_for('+254712345678', 'Q-1'); assert a == lead_id_for('+254712345678', 'Q-1') and '254712345678' not in a
    assert a != lead_id_for('+254712345678', 'Q-2')
