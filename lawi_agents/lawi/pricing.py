"""Pricing tools: quotes are built by code with Decimal arithmetic. The pricing agent
never calculates prices itself; it calls these tools and reports their output."""
import hashlib
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from . import config as C
from .rates import resident_rate_check
from .util import brief_sig

Q2 = Decimal('0.01')
EXCLUSIONS = ['International flights', 'Visas and entry fees', 'Tips and gratuities',
              'Travel and medical evacuation insurance', 'Optional activities not listed']


def _d(x): return Decimal(str(x))
def _r(x): return float(_d(x).quantize(Q2, ROUND_HALF_UP))


def _group_stays(days):
    runs = []
    for d in days:
        if not d['stay']: continue
        if runs and runs[-1]['id'] == d['stay']['id']: runs[-1]['nights'] += 1
        else: runs.append({'id': d['stay']['id'], 'name': d['stay']['name'], 'nights': 1})
    return runs


def build_quote(itinerary, brief, market, currency, fx_date, supplier, research=None, today=None):
    today = today or date(2026, 12, 2)
    category, cat_flags = resident_rate_check(brief, 'KE', market)
    adults = brief['adults']; kids = brief.get('children_ages') or []
    pax = adults + len(kids)
    units = _d(adults) + _d(C.CHILD_FACTOR) * len(kids)
    flags = list(cat_flags)
    lines, refs, valid_tos = [], [], []

    research_price = {o['id']: o['price_pp_night'] for o in (research or {}).get('options', {}).get('stays', [])}
    for run in _group_stays(itinerary['days']):
        rate = supplier.get_rate(run['id'], category)            # live, authoritative
        if run['id'] in research_price and research_price[run['id']] != rate:
            flags.append(f"price_changed:{run['id']}")
        net = _d(rate) * run['nights'] * units
        lines.append({'description': f"{run['name']}: {run['nights']} nights", 'net': net})
        refs.append(run['id']); valid_tos.append(supplier.stay_valid_to(run['id']))
    for d in itinerary['days']:
        for aid in d['activities']:
            a = supplier.get_activity(aid)
            lines.append({'description': a['name'], 'net': _d(a['price_pp']) * units})
            refs.append(aid)
        for l in d['legs']:
            lines.append({'description': f"{l['mode'].title()}: {l['from']} to {l['to']}", 'net': _d(l['price_pp']) * units})
            refs.append(f"route:{l['from']}-{l['to']}-{l['mode']}")

    net_total = sum((l['net'] for l in lines), Decimal(0))
    markup = _d(C.MARKUP[market])
    sell_usd = net_total * (1 + markup)
    margin = (sell_usd - net_total) / sell_usd if sell_usd else Decimal(0)
    fx = _d(C.FX[currency])
    public_lines = [{'description': l['description'], 'amount': _r(l['net'] * (1 + markup) * fx)} for l in lines]
    total = _r(sum((_d(l['amount']) for l in public_lines), Decimal(0)))
    per_person = _r(_d(total) / pax)

    reasons = []
    if float(margin) < C.MARGIN_FLOOR: reasons.append('margin_below_floor')
    budget_in_q = _d(brief['budget_pp']) / _d(C.FX[brief['currency']]) * fx
    if _d(per_person) > budget_in_q * (1 + _d(C.BUDGET_TOLERANCE)): reasons.append('over_budget')
    if float(net_total) > C.BUDGET_THRESHOLD_USD: flags.append('budget_over_threshold')
    if pax > C.GROUP_THRESHOLD: flags.append('group_over_threshold')
    if float(sell_usd) > C.HIGH_VALUE_THRESHOLD_USD: flags.append('high_value_requires_senior_approval')

    expires = min([today + timedelta(days=C.QUOTE_TTL_DAYS)] + [date.fromisoformat(v) for v in valid_tos])
    deposit = _r(_d(total) * _d(C.DEPOSIT_SHARE)); balance = _r(_d(total) - _d(deposit))
    start = brief.get('start_date')
    due = (date.fromisoformat(start) - timedelta(days=60)).isoformat() if start else 'to be confirmed'
    schedule = [{'label': 'Deposit', 'amount': deposit, 'due': 'on confirmation'}]
    if market in ('B', 'C'):
        third = _r(_d(balance) / 3)
        schedule += [{'label': f'Instalment {i}', 'amount': third if i < 3 else _r(_d(balance) - 2 * _d(third)),
                      'due': due if i == 3 else 'monthly'} for i in (1, 2, 3)]
    else:
        schedule.append({'label': 'Balance', 'amount': balance, 'due': due})
    qid = 'Q-' + hashlib.sha1(f"{itinerary['id']}|{brief_sig(brief)}|{currency}|{fx_date}".encode()).hexdigest()[:10]
    return {'id': qid, 'itinerary_id': itinerary['id'], 'currency': currency, 'fx_date': fx_date,
            'per_person': per_person, 'total': total, 'expires_at': expires.isoformat(),
            'lines': public_lines, 'exclusions': EXCLUSIONS, 'payment_schedule': schedule,
            'status': 'needs_review' if reasons else 'valid', 'pax': pax, 'rate_category': category,
            'internal': {'net_usd': _r(net_total), 'markup': C.MARKUP[market], 'margin': round(float(margin), 4),
                         'reasons': reasons, 'flags': sorted(set(flags)), 'supplier_refs': refs}}


def check_margin(quote):
    m = quote['internal']['margin']
    return {'margin': m, 'ok': m >= C.MARGIN_FLOOR, 'floor': C.MARGIN_FLOOR}


def quote_is_valid(quote, today=None):
    today = today or date(2026, 12, 2)
    return bool(quote) and quote.get('status') == 'valid' and date.fromisoformat(quote['expires_at']) >= today


def indicative_range(quote, band=None):
    """Referral mode: the traveler sees an estimate range, never a binding quote."""
    band = _d(C.ESTIMATE_BAND if band is None else band)
    pp = _d(quote['per_person'])
    return {'low': _r(pp * (1 - band)), 'high': _r(pp * (1 + band)), 'band': float(band)}


def public_view(quote, referral=False):
    """What the traveler may see: never net rates, margins or supplier refs. In referral mode there
    is also no payment schedule, because Lawi does not take payment."""
    drop = {'internal'} | ({'payment_schedule'} if referral else set())
    return {k: v for k, v in quote.items() if k not in drop}
