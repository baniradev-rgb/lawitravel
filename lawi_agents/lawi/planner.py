"""Planner: builds day-by-day itineraries from the Part 2 template and the research
results. It only uses options present in research and passes every variant through
the validator. A variant that fails validation is never returned."""
from .util import add_days, brief_sig
from .validator import validate_itinerary
from .mock.supplier import TRANSFERS

TEMPLATES = {
    'kenya_10d': dict(
        title='Kenya Migration Safari and Coast (10 days)', long_haul=True,
        segments=[('Nairobi', 'hotel', 1), ('Laikipia', 'camp', 2), ('Maasai Mara', 'camp', 4), ('Diani', 'beach', 2)],
        start_leg=None, departure_leg=None, extra_departure_day=True,
        activities={('Laikipia', 1): ['ACT-LKP-CONSERV'], ('Maasai Mara', 1): ['ACT-MARA-BALLOON'], ('Diani', 1): ['ACT-DIA-DHOW']}),
    'kenya_family_7d': dict(
        title='Family Homecoming and Mara Safari (7 days)', long_haul=True,
        segments=[('Nairobi', 'hotel', 3), ('Maasai Mara', 'camp', 3)],
        start_leg=None, departure_leg=('Maasai Mara', 'Nairobi', 'flight'), extra_departure_day=True,
        activities={('Nairobi', 1): ['ACT-NBO-KAREN']}),
    'weekend_3d': dict(
        title='Laikipia Weekend Escape (3 days)', long_haul=False,
        segments=[('Laikipia', 'camp', 2)],
        start_leg=('Nairobi', 'Laikipia', 'road'), departure_leg=('Laikipia', 'Nairobi', 'road'), extra_departure_day=True,
        activities={('Laikipia', 1): ['ACT-LKP-CONSERV']}),
}
PLAN_B = {
    'Nairobi': 'If traffic or weather delays plans, swap the city activity for a relaxed hotel afternoon.',
    'Laikipia': 'If rain closes tracks, switch to the conservancy visit and shift the game drive to the afternoon.',
    'Maasai Mara': 'If rain closes tracks, use camp activities and move drives to the best window. Sightings are never guaranteed.',
    'Diani': 'If the sea is rough, swap the dhow trip for a spa or pool day.',
}
HUMAN_TOUCH = {
    'Nairobi': 'Welcome note from your designer and a short call to confirm plans.',
    'Laikipia': 'Introduction to a local conservation guide.',
    'Maasai Mara': 'Sundowner set up by the camp team, with a celebration touch if relevant.',
    'Diani': 'A farewell dinner suggestion from the local team.',
}
TIERS = ['value', 'balanced', 'premium']


def choose_template(brief, market):
    if market == 'C':
        return 'weekend_3d'
    if market == 'B':
        return 'kenya_family_7d'
    return 'kenya_10d'


def template_regions(key):
    return [s[0] for s in TEMPLATES[key]['segments']]


def template_legs(key):
    """All (origin, dest, mode) legs a template needs, for research to price and time."""
    t, legs, prev = TEMPLATES[key], [], None
    if t['start_leg']: legs.append(t['start_leg'])
    for loc, _, _ in t['segments']:
        if prev: legs += _legs_between(prev, loc)
        prev = loc
    if t['departure_leg']: legs.append(t['departure_leg'])
    return legs


def _legs_between(prev, nxt):
    if (prev, nxt, 'flight') in TRANSFERS:
        return [(prev, nxt, 'flight')]
    return [(prev, 'Nairobi', 'flight'), ('Nairobi', nxt, 'flight')]   # connect via the hub


def _leg_dict(supplier, o, d, m, connection=False):
    t = supplier.get_transfer(o, d, m)
    return {'mode': m, 'from': o, 'to': d, 'hours': t['hours'], 'price_pp': t['price_pp'],
            'international': False, 'connection_buffer_min': 90 if connection else 0}


def build_itinerary(key, tier, brief, research, supplier):
    t, opts = TEMPLATES[key], research['options']
    kids = brief.get('children_ages') or []
    youngest = min(kids) if kids else None
    gaps, days, n = [], [], 0
    prev = None
    start = brief.get('start_date')
    for si, (loc, typ, nights) in enumerate(t['segments']):
        cands = [s for s in opts['stays'] if s['region'] == loc and s['tier'] == tier
                 and (youngest is None or s['min_age'] <= youngest)]
        if not cands:
            return None, [f'no {tier} stay in {loc} suitable for this party']
        stay = cands[0]
        for night in range(nights):
            n += 1
            legs = []
            if night == 0:
                if si == 0 and t['start_leg']:
                    legs = [_leg_dict(supplier, *t['start_leg'])]
                elif prev:
                    pl = _legs_between(prev, loc)
                    legs = [_leg_dict(supplier, *l, connection=(i > 0)) for i, l in enumerate(pl)]
            acts = []
            for aid in t['activities'].get((loc, night), []):
                act = next((a for a in opts['activities'] if a['id'] == aid), None)
                if not act: continue
                if aid == 'ACT-MARA-BALLOON' and tier != 'premium': continue
                if youngest is not None and act['min_age'] > youngest: continue
                acts.append(aid)
            days.append({'day': n, 'date': add_days(start, n - 1), 'location': loc,
                         'stay': {'id': stay['id'], 'name': stay['name'], 'type': stay['type'], 'tier': tier},
                         'legs': legs, 'activities': acts, 'plan_b': PLAN_B[loc], 'human_touch': HUMAN_TOUCH[loc]})
        prev = loc
    if t['extra_departure_day']:
        n += 1
        legs = [_leg_dict(supplier, *t['departure_leg'])] if t['departure_leg'] else []
        days.append({'day': n, 'date': add_days(start, n - 1), 'location': prev, 'stay': None,
                     'legs': legs, 'activities': [], 'plan_b': PLAN_B[prev],
                     'human_touch': 'Airport farewell and a thank-you message from your designer.'})
    return {'id': f'{key}:{tier}', 'template': key, 'tier': tier, 'title': t['title'],
            'days': days, 'brief_sig': brief_sig(brief)}, gaps


def plan(brief, market, research, supplier, kb, hint=None):
    key = choose_template(brief, market)
    variants, gaps = [], []
    for tier in TIERS:
        itin, g = build_itinerary(key, tier, brief, research, supplier)
        if itin is None:
            gaps += [f'{tier}: {x}' for x in g]; continue
        v = validate_itinerary(itin, brief, research, supplier, kb, market)
        itin['validation'] = v
        if v['passed']:
            variants.append(itin)
        else:
            gaps.append(f"{tier}: failed validation ({[c['rule'] for c in v['checks'] if not c['passed']]})")
    order = {'value': 0, 'balanced': 1, 'premium': 2}
    selected = None
    if variants:
        pref = 'value' if hint == 'value' else 'balanced'
        selected = next((v for v in variants if v['tier'] == pref), variants[0])
    return {'variants': variants, 'selected': selected, 'gaps': gaps, 'template': key}
