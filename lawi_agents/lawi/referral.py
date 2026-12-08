"""Referral mode: Lawi plans the trip and connects the traveler with a licensed partner operator,
who confirms prices and availability and takes the booking. Lawi does not place holds or take
payments. The traveler must explicitly agree to share their details first."""
import hashlib
from .flags import BLOCKING
from .pricing import quote_is_valid

# (field, how it is described to the traveler). Only these are ever put in a lead.
SHARED = [('contact_name', 'your name'), ('phone', 'your WhatsApp number'),
          ('contact_email', 'your email, if you gave one'), ('dates', 'your dates or season'),
          ('party', "your group size and children's ages"), ('budget', 'your budget per person'),
          ('interests', 'what you want to see and do'), ('style', 'your preferred style'),
          ('origin', 'where you travel from and your passport country, so prices and rates are right')]
NOT_SHARED = 'medical or health details and any documents'


def consent_text():
    return ("I'll share " + ', '.join(d for _, d in SHARED[:-1]) + ' and ' + SHARED[-1][1] +
            f". I won't share {NOT_SHARED}.")


def estimate_message(quote, title, operator_known=True):
    est = quote['estimate']
    return (f"Your plan is ready: {title}. Indicative estimate: {est['low']:,.0f} to {est['high']:,.0f} {quote['currency']} per person. "
            "That is an estimate only; the partner operator confirms final prices and availability. "
            "Shall I connect you with a licensed partner operator? " + consent_text() +
            " Reply YES to connect, or tell me what to change.")


def check_referral_gates(quote, approval, flags, today=None):
    reasons = []
    approval = approval or {}
    if not quote: return ['no_quote']
    if not approval.get('designer_approved'): reasons.append('designer_not_approved')
    if approval.get('quote_id') != quote.get('id'): reasons.append('approval_is_for_a_different_quote')
    if not (approval.get('consent_to_share') and approval.get('consent_at')): reasons.append('no_consent_to_share')
    if not quote_is_valid(quote, today): reasons.append('estimate_invalid_or_expired')
    blocked = sorted(set(flags or []) & BLOCKING)
    if blocked: reasons.append(f'open_blocking_flags:{blocked}')
    return reasons


def lead_id_for(phone, quote_id):
    return 'L-' + hashlib.sha256(f'{phone}|{quote_id}|referral'.encode()).hexdigest()[:12]


def build_lead(state, operator, lead_id):
    """Only consented fields. Never health details, documents, margins or internal flags."""
    b, q, it = state['trip_brief'], state['quote'], state['itinerary']
    when = f"{b['start_date']} to {b.get('end_date', '?')}" if b.get('start_date') else b.get('season')
    return {'lead_id': lead_id, 'operator_id': operator.id, 'market': state.get('market'),
            'name': b.get('contact_name'), 'whatsapp': state.get('phone'), 'email': b.get('contact_email'),
            'dates': when, 'adults': b.get('adults'), 'children_ages': b.get('children_ages') or [],
            'budget_pp': b.get('budget_pp'), 'currency': b.get('currency'),
            'interests': b.get('interests', []), 'style': b.get('style'),
            'travelling_from': b.get('residence'), 'passports': b.get('passports', []),
            'suggested_plan': {'title': it['title'], 'tier': it['tier'], 'template': it['template']},
            'estimate_per_person': q.get('estimate'), 'estimate_currency': q['currency'],
            'note': 'Estimate only. Please confirm prices and availability directly with the traveler.'}
