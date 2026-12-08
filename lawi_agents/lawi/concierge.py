"""Concierge: pre-trip pack, in-trip help and disruption monitoring. It may PROPOSE
rebooking options but never executes a change or a payment: a human confirms."""
import re
from .config import DUTY_PHONE
from .security import redact_pii


class FlightStatusMock:
    """Stand-in for FlightAware/Cirium. statuses: {(flight_no, date): {'status', 'delay_min'}}"""
    def __init__(self, statuses=None):
        self.statuses = statuses or {}
    def get(self, flight_no, date):
        return self.statuses.get((flight_no, date), {'status': 'on_time', 'delay_min': 0})


DELAY_ALERT_MIN = 60


def scan_disruptions(trip, flight_status):
    events = []
    for f in (trip or {}).get('flights', []):
        s = flight_status.get(f['flight_no'], f['date'])
        if s['status'] == 'cancelled':
            events.append({'key': f"{f['flight_no']}:{f['date']}:cancelled", 'type': 'cancellation', 'flight': f['flight_no'],
                           'route': f['route'], 'date': f['date'], 'detail': 'cancelled'})
        elif s['status'] == 'delayed' and s.get('delay_min', 0) >= DELAY_ALERT_MIN:
            events.append({'key': f"{f['flight_no']}:{f['date']}:delay", 'type': 'delay', 'flight': f['flight_no'],
                           'route': f['route'], 'date': f['date'], 'detail': f"delayed {s['delay_min']} min"})
    return events


def propose_rebooking_options(event, alternatives):
    """Proposals only. Nothing is booked or paid here."""
    opts = [dict(a, requires_human_confirmation=True, executed=False)
            for a in alternatives if a['route'] == event['route'] and a['flight'] != event['flight']]
    return opts


def shorten(msg, limit=300):
    """Low-bandwidth messaging: keep messages short for poor coverage."""
    return msg if len(msg) <= limit else msg[:limit - 1].rsplit(' ', 1)[0] + '...'


EMERGENCY = re.compile(r'injur|\bill\b|\bsick\b|hospital|robbed|attack|stolen|lost (my )?passport|stranded|unsafe|accident|missing|emergency|bleeding|\bhelp!', re.I)
COMPLAINT = re.compile(r'complain|unacceptable|terrible|disappointed|refund|worst|scam', re.I)
VISA = re.compile(r'\bvisa|entry requirement|vaccin|yellow fever', re.I)
REBOOK = re.compile(r'rebook|change (my|our) flight|missed (my|our) flight|cancel(led)? flight', re.I)


def handle_traveler_message(text, trip):
    """Returns {'message', 'escalated', 'flags', 'actions_taken'}. No medical or legal advice."""
    clean, pii = redact_pii(text or '')
    flags = ['pii_in_chat'] if pii else []
    if EMERGENCY.search(clean):
        return {'message': shorten("I'm so sorry. If anyone is in immediate danger, contact local emergency services first. "
                                   f"I've alerted our duty team and a person will call you now. Duty line: {DUTY_PHONE}. "
                                   "Please tell me where you are."),
                'escalated': True, 'flags': flags + ['emergency'], 'actions_taken': ['escalate_to_human', 'share_emergency_contacts']}
    if COMPLAINT.search(clean):
        return {'message': "I'm sorry about that, and I'm passing this to a person who can help right away.",
                'escalated': True, 'flags': flags + ['complaint'], 'actions_taken': ['escalate_to_human']}
    if REBOOK.search(clean):
        return {'message': "I'm sorry for the trouble. I'm checking options now, and a person will confirm any change with you before anything is booked.",
                'escalated': True, 'flags': flags + ['disruption'], 'actions_taken': ['propose_rebooking_options', 'escalate_to_human']}
    if VISA.search(clean):
        return {'message': 'Entry and health rules depend on your passport and change often. Please check the official government portal; your designer will confirm the details for you.',
                'escalated': False, 'flags': flags + ['visa_review'], 'actions_taken': ['share_general_guidance']}
    return {'message': shorten("Happy to help. I'm looking into that now and will reply shortly."),
            'escalated': False, 'flags': flags, 'actions_taken': ['lookup_started']}


def pretrip_pack(brief, booking, mode='full', operator_name=None):
    items = [
        'Check entry requirements on the official government portal for your passport (your designer will confirm).',
        'Passports should be valid for at least 6 months after your travel start date.',
        'Ask a doctor or travel clinic about health requirements and vaccinations that apply to you.',
        'Keep travel and medical evacuation insurance details with you.',
        ('Ask your operator for your itinerary and vouchers as soon as they confirm, and save them offline.' if mode == 'referral'
         else 'Download your offline pack (vouchers and itinerary PDF) before you leave coverage.'),
        f'Save our 24/7 duty line: {DUTY_PHONE}.',
    ]
    if mode == 'referral':
        who = operator_name or 'your partner operator'
        return {'items': items, 'message': shorten(
            f"{who} will contact you to confirm prices and availability. Meanwhile: check entry rules for your passport, "
            'passport validity (6 months), health checks and insurance. Ask me anything about your trip.', 300)}
    return {'items': items, 'message': shorten(
        'Your trip is confirmed! Your pre-trip checklist is ready: entry rules, passport validity, health checks, '
        'insurance and your offline pack. Reply here with any question.', 300)}
