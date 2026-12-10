"""Steps 2 to 7 wired together: the supervisor graph end to end, with the designer-review
interrupt, the traveler confirmation, the booking subgraph and the concierge."""
from datetime import date
from lawi.graph import LawiApp, Deps
from lawi.concierge import FlightStatusMock
from .test_intake import ANSWERS_A

def run_intake(app, answers, market='A', phone='+14155550100'):
    app.say('Hi', market=market, phone=phone)
    for a in answers: app.say(a)

def to_designer_review(app, **kw):
    run_intake(app, ANSWERS_A, **kw)
    return app.pending()

def test_full_journey_to_confirmed_booking_and_concierge():
    app = LawiApp(Deps(mode='full'))
    p = to_designer_review(app)
    # --- designer review is an interrupt carrying the itinerary, public quote and internal margin
    assert p['type'] == 'designer_review' and p['quote_internal']['margin'] >= 0.18
    assert p['itinerary']['validation']['passed'] and 'internal' not in p['quote_public']
    assert app.state.get('booking') is None                        # nothing booked yet
    app.resume({'designer_approved': True, 'notes': 'Looks great'})
    assert 'Reply YES' in app.last_reply() and app.pending() is None
    assert not app.state['approval'].get('traveler_confirmed')
    app.say('yes')                                                 # traveler confirms -> booking subgraph starts
    form = app.pending(); assert form['type'] == 'traveler_form' and form['expected_travelers'] == 2
    app.resume({'travelers': [{'full_name': 'A', 'nationality': 'US', 'passport_expiry': '2030-01-01'},
                              {'full_name': 'B', 'nationality': 'US', 'passport_expiry': '2030-01-01'}]})
    pay = app.pending(); assert pay['type'] == 'await_payment'
    link_id = next(iter(app.deps.payments.links))
    payload, sig = app.deps.payments.simulate_webhook(link_id, 'paid')
    app.resume({'payload': payload, 'signature': sig})
    st = app.state
    assert st['booking']['status'] == 'confirmed' and st['booking']['vouchers']
    assert 'pre-trip checklist' in app.last_reply() and st['booking']['pretrip_sent']
    # in-trip: a disruption is detected, options are proposed, a person is pulled in
    app.deps.flight_status.statuses[('KQ100', '2026-07-13')] = {'status': 'cancelled'}
    app.say('Where can I get lunch near the camp?', trip={'flights': [{'flight_no': 'KQ100', 'date': '2026-07-13', 'route': 'MARA-NBO'}],
            'alternatives': [{'flight': 'KQ102', 'route': 'MARA-NBO'}]})
    assert any('KQ102' in m.content for m in app.state['messages'] if m.type == 'ai')
    assert app.pending()['type'] == 'handoff' and 'disruption' in app.pending()['flags']

def test_booking_cannot_start_before_both_approvals():
    app = LawiApp(Deps(mode='full')); to_designer_review(app)
    assert app.pending()['type'] == 'designer_review'
    assert app.state.get('booking') is None and not app.deps.supplier.holds
    app.resume({'designer_approved': True})
    assert not app.deps.supplier.holds                             # still waiting for the traveler's YES

def test_designer_rejection_triggers_replan_and_new_review():
    app = LawiApp(Deps(mode='full')); to_designer_review(app)
    first = app.state['quote']['id']
    app.resume({'designer_approved': False, 'notes': 'value'})
    p = app.pending()
    assert p['type'] == 'designer_review' and p['itinerary']['tier'] == 'value'
    assert app.state['quote']['id'] != first

def test_over_budget_replans_once_to_value_tier_then_asks_a_designer():
    app = LawiApp(Deps(mode='full'))
    answers = list(ANSWERS_A); answers[8] = '$3,000 per person'
    run_intake(app, answers)
    p = app.pending()
    assert p['type'] == 'designer_review' and app.state['replans'] == 1
    assert p['itinerary']['tier'] == 'value'
    assert p['quote_internal']['reasons'] == ['over_budget'] or 'over_budget' in p['quote_internal']['reasons']

def test_bereavement_hands_off_to_a_human_and_stops_automation():
    app = LawiApp(Deps(mode='full')); app.say('Hi', market='B', phone='+14155550100')
    for a in ['Yes', 'English', 'Visiting family', 'We are flying home for a funeral']: app.say(a)
    p = app.pending()
    assert p['type'] == 'handoff' and 'bereavement' in p['flags']
    assert not app.deps.supplier.holds and app.state.get('quote') is None
    app.resume({'resolved': False})                                # human keeps the case
    assert app.state['awaiting_user'] is True

def test_card_number_never_reaches_state_or_crm():
    app = LawiApp(Deps(mode='full')); app.say('Hi', market='A', phone='+14155550100')
    app.say('Yes'); app.say('English'); app.say('my card is 4111 1111 1111 1111')
    assert '4111' not in str(app.state['messages']) and 'pii_in_chat' in app.state['flags']

def test_forged_payment_webhook_is_ignored_and_booking_stays_pending():
    app = LawiApp(Deps(mode='full')); to_designer_review(app)
    app.resume({'designer_approved': True}); app.say('yes')
    app.resume({'travelers': [{'full_name': 'A', 'nationality': 'US', 'passport_expiry': '2030-01-01'},
                              {'full_name': 'B', 'nationality': 'US', 'passport_expiry': '2030-01-01'}]})
    link_id = next(iter(app.deps.payments.links))
    payload, _ = app.deps.payments.simulate_webhook(link_id, 'paid')
    app.resume({'payload': payload, 'signature': 'forged'})
    assert app.pending()['type'] == 'await_payment'                # still waiting for a genuine webhook

def test_payment_failure_releases_holds_and_pulls_in_a_human():
    app = LawiApp(Deps(mode='full')); to_designer_review(app)
    app.resume({'designer_approved': True}); app.say('yes')
    app.resume({'travelers': [{'full_name': 'A', 'nationality': 'US', 'passport_expiry': '2030-01-01'},
                              {'full_name': 'B', 'nationality': 'US', 'passport_expiry': '2030-01-01'}]})
    link_id = next(iter(app.deps.payments.links))
    payload, sig = app.deps.payments.simulate_webhook(link_id, 'failed')
    app.resume({'payload': payload, 'signature': sig})
    assert all(h['status'] == 'cancelled' for h in app.deps.supplier.holds.values())
    assert app.pending()['type'] == 'handoff' and 'payment_problem' in app.pending()['flags']

def test_supplier_hold_failure_is_compensated_in_the_graph():
    from lawi.mock.supplier import SupplierMock
    app = LawiApp(Deps(supplier=SupplierMock(fail_hold_on={'MARA-C2'}), mode='full')); to_designer_review(app)
    app.resume({'designer_approved': True}); app.say('yes')
    assert app.pending()['type'] == 'handoff' and 'payment_problem' in app.pending()['flags']
    assert all(h['status'] == 'cancelled' for h in app.deps.supplier.holds.values())

def test_market_c_regional_flow_gets_local_currency_quote_and_weekend_template():
    app = LawiApp(Deps(mode='full'))
    answers = ['Yes', 'English', 'Weekend getaway', 'A long weekend away', 'bush and wildlife',
               '2026-07-03 to 2026-07-05', 'Fixed', '2 adults', '60000 KES', 'Classic lodges', 'None',
               'Kenyan, I live in Kenya', 'Lerato Fan, evenings', 'Looks right']
    run_intake(app, answers, market='C', phone='+254712345678')
    p = app.pending()
    assert p['type'] == 'designer_review' and p['quote_public']['currency'] == 'KES'
    assert p['itinerary']['template'] == 'weekend_3d' and p['quote_public']['rate_category'] == 'resident'
