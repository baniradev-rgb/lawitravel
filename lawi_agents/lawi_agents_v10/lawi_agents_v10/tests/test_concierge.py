"""Step 7: concierge and disruption monitoring."""
from lawi.concierge import (FlightStatusMock, scan_disruptions, propose_rebooking_options,
                            handle_traveler_message, pretrip_pack, shorten)

TRIP = {'flights': [{'flight_no': 'KQ100', 'date': '2026-07-13', 'route': 'MARA-NBO'},
                    {'flight_no': 'KQ200', 'date': '2026-07-17', 'route': 'NBO-DIA'}]}
ALTS = [{'flight': 'KQ102', 'route': 'MARA-NBO', 'departs': '15:00'},
        {'flight': 'KQ100', 'route': 'MARA-NBO', 'departs': '09:00'},
        {'flight': 'KQ900', 'route': 'NBO-DIA', 'departs': '11:00'}]

def test_on_time_flights_raise_nothing():
    assert scan_disruptions(TRIP, FlightStatusMock()) == []

def test_cancellation_and_long_delay_detected_short_delay_ignored():
    fs = FlightStatusMock({('KQ100', '2026-07-13'): {'status': 'cancelled', 'delay_min': 0},
                           ('KQ200', '2026-07-17'): {'status': 'delayed', 'delay_min': 45}})
    ev = scan_disruptions(TRIP, fs)
    assert [e['type'] for e in ev] == ['cancellation']          # 45 min delay is below the alert threshold
    fs.statuses[('KQ200', '2026-07-17')] = {'status': 'delayed', 'delay_min': 120}
    assert {e['type'] for e in scan_disruptions(TRIP, fs)} == {'cancellation', 'delay'}

def test_rebooking_is_proposed_never_executed():
    fs = FlightStatusMock({('KQ100', '2026-07-13'): {'status': 'cancelled'}})
    ev = scan_disruptions(TRIP, fs)[0]
    opts = propose_rebooking_options(ev, ALTS)
    assert [o['flight'] for o in opts] == ['KQ102']             # same route, different flight
    assert all(o['requires_human_confirmation'] and o['executed'] is False for o in opts)

def test_emergency_escalates_immediately_without_medical_advice():
    r = handle_traveler_message('My husband is bleeding and we need help!', TRIP)
    assert r['escalated'] and 'emergency' in r['flags']
    assert 'emergency services' in r['message'] and '{DUTY_PHONE}' in r['message']
    assert not any(w in r['message'].lower() for w in ('take ', 'dose', 'apply', 'medication'))

def test_complaint_escalates_without_arguing():
    r = handle_traveler_message('This is unacceptable, I want a refund', TRIP)
    assert r['escalated'] and 'complaint' in r['flags'] and 'sorry' in r['message'].lower()

def test_visa_question_is_general_with_review_flag():
    r = handle_traveler_message('Do I need a visa for Kenya?', TRIP)
    assert 'visa_review' in r['flags'] and 'designer will confirm' in r['message'] and not r['escalated']

def test_rebooking_request_escalates_for_human_confirmation():
    r = handle_traveler_message('We missed our flight, please rebook us', TRIP)
    assert r['escalated'] and 'disruption' in r['flags'] and 'before anything is booked' in r['message']

def test_card_numbers_in_trip_chat_are_flagged():
    r = handle_traveler_message('pay with 4111 1111 1111 1111', TRIP)
    assert 'pii_in_chat' in r['flags']

def test_low_bandwidth_messages_are_short_and_pretrip_pack_is_complete():
    assert len(shorten('word ' * 200)) <= 300
    p = pretrip_pack({}, {})
    assert len(p['message']) <= 300 and any('offline pack' in i for i in p['items'])
    assert any('official government portal' in i for i in p['items'])   # no visa verdict
