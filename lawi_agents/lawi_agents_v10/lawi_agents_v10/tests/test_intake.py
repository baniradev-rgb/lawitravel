"""Step 2: test the intake agent and CRM tools against the Part 4 flow."""
from lawi.intake import IntakeFlow, STEPS
from lawi.schemas import missing_fields, TripBrief
from lawi.tools.crm import CRM, detect_currency

FLOW = IntakeFlow()

def drive(market, answers, phone='+14155550100'):
    turn = FLOW.start(market)
    cursor, brief, flags, transcript = turn['cursor'], {}, [], [turn['message']]
    for ans in answers:
        turn = FLOW.process(cursor, True, ans, brief, market, phone)
        brief = turn['brief_updates'] or brief
        flags += turn['flags']; cursor = turn['cursor']; transcript.append(turn['message'])
        if turn['handoff'] or turn['done']: break
    return turn, brief, flags, transcript

ANSWERS_A = ['Yes, continue', 'English', 'First safari', 'A calm, special week with big cats',
             'big cats and migration, beach', '2026-07-10 to 2026-07-20', 'Fixed', '2 adults',
             '$9,000 per person', 'Tented camps', 'We are celebrating an anniversary',
             'US passport, I live in the US', 'Sam Carter, sam@example.com, evenings', 'Looks right']

def test_market_a_full_flow_completes_with_valid_brief():
    turn, brief, flags, _ = drive('A', ANSWERS_A)
    assert turn['done'] and missing_fields(brief) == []
    TripBrief(**brief)                       # passes the strict schema
    assert brief['currency'] == 'USD' and brief['adults'] == 2
    assert brief['passports'] == ['US'] and brief['residence'] == 'US'

def test_market_b_family_with_children_and_elders():
    answers = ['Yes', 'English', 'Family adding a safari', 'Home for December with the family',
               'safari, culture', '2026-12-18 to 2027-01-02', 'Plus or minus a week',
               '3 adults, children (8, 11), grandmother traveling', '4,000 USD, instalments please',
               'Classic lodges', 'Vegetarian meals', 'US and Kenyan passports, I live in the US',
               'Nia Fan, nia@example.com', 'Looks right']
    turn, brief, flags, _ = drive('B', answers)
    assert turn['done'] and brief['children_ages'] == [8, 11] and brief['elders'] is True
    assert brief['payment_pref'] == 'instalment' and set(brief['passports']) == {'US', 'KE'}

def test_market_c_local_currency_from_phone_prefix():
    answers = ['Yes', 'English', 'Weekend getaway', 'A long weekend away', 'bush and wildlife',
               'a month: July', 'Flexible', '2 adults', 'about 35000', 'Classic lodges', 'None',
               'Kenyan, I live in Kenya', 'Lerato Fan, evenings', 'Looks right']
    turn, brief, flags, _ = drive('C', answers, phone='+254712345678')
    assert turn['done'] and brief['currency'] == 'KES' and brief['residence'] == 'KE'
    assert detect_currency('+27821234567') == 'ZAR' and detect_currency('+447700900123') == 'GBP'

def test_first_message_discloses_ai_and_asks_consent():
    for m in 'ABC':
        t = FLOW.start(m)
        assert 'AI' in t['message'] and 'save your answers' in t['message']

def test_consent_declined_stops_and_saves_nothing():
    turn, brief, flags, _ = drive('A', ['Not now'])
    assert 'consent_declined' in flags and turn['handoff'] and not brief.get('consent')

def test_bereavement_routes_to_human_immediately():
    turn, _, flags, _ = drive('B', ['Yes', 'English', 'Visiting family', 'We are flying home for a funeral'])
    assert 'bereavement' in flags and turn['handoff']

def test_card_number_is_redacted_and_never_stored():
    turn, brief, flags, transcript = drive('A', ['Yes', 'English', 'First safari',
                                                 'my card is 4111 1111 1111 1111 use it'])
    assert 'pii_in_chat' in flags
    assert '4111' not in str(brief) and '4111' not in ' '.join(transcript)

def test_medical_detail_is_not_stored_but_flagged():
    answers = ANSWERS_A[:10] + ['I have diabetes and take insulin']
    turn, brief, flags, _ = drive('A', answers)
    assert 'health' in flags and 'insulin' not in str(brief)

def test_price_question_gets_indicative_answer_and_flow_continues():
    turn, brief, flags, _ = drive('A', ['Yes', 'English', 'How much does this cost?'])
    assert 'designer will confirm' in turn['message'] and turn['cursor'] == 'traveler_type'

def test_discount_request_is_declined():
    turn, _, flags, _ = drive('A', ['Yes', 'English', 'First safari', 'Can I get a discount?'])
    assert "can't offer discounts" in turn['message'] and 'discount_request' in flags

def test_visa_question_is_general_with_human_review_flag():
    turn, _, flags, _ = drive('A', ['Yes', 'English', 'Do I need a visa?'])
    assert 'visa_review' in flags and 'designer will confirm' in turn['message']

def test_are_you_a_bot_answers_honestly():
    turn, *_ = drive('C', ['Yes', 'English', 'are you a bot?'])
    assert "I'm an AI" in turn['message']

def test_human_request_and_stop_and_minor():
    assert 'handoff' in drive('A', ['Yes', 'I want to talk to a person'])[2]
    assert 'opt_out' in drive('A', ['Yes', 'stop'])[2]
    assert 'minor' in drive('A', ['Yes', "I'm 15 and want to book"])[2]

def test_crm_roundtrip_and_resume():
    crm = CRM(); crm.upsert_brief('+1', {'adults': 2})
    assert crm.get_brief('+1') == {'adults': 2} and crm.get_profile('+1') is not None
    assert crm.get_brief('+2') is None

def test_per_person_in_a_budget_answer_is_not_a_handoff():
    answers = ANSWERS_A[:8] + ['I want a budget of $9,000 per person']
    turn, brief, flags, _ = drive('A', answers)
    assert 'handoff' not in flags and brief['budget_pp'] == 9000
