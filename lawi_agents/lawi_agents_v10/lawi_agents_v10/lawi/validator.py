"""Deterministic itinerary validator. The LLM proposes, this verifies."""
from .tools.routing import flight_connection_check
from .util import travel_month, add_days

ROAD_CAP_H = 6.0
ROUTE_TOLERANCE_H = 0.25
MAX_CHANGES_PER_7 = 3
PEAK_THREE_NIGHT_PLACES = {'Maasai Mara', 'Serengeti'}   # 3-night minimum in peak season


def validate_itinerary(itin, brief, research, supplier, kb, market):
    days, checks = itin['days'], []
    def add(rule, ok, detail=''):
        checks.append({'rule': rule, 'passed': bool(ok), 'detail': detail})

    long_haul = market in ('A', 'B')
    d1 = days[0]
    d1_hours = sum(l['hours'] for l in d1['legs'])
    add('arrival_day_light', (not long_haul) or (not d1['activities'] and d1_hours <= 2),
        'Day 1 after long-haul travel: no activities, transfers up to 2h')

    month = travel_month(brief)
    runs, cur = [], None
    for d in days:
        sid = d['stay']['id'] if d['stay'] else None
        if cur and cur['id'] == sid and sid:
            cur['nights'] += 1
        else:
            cur = {'id': sid, 'nights': 1, 'stay': d['stay'], 'loc': d['location']} if sid else None
            if cur: runs.append(cur)
    for r in runs:
        if r['stay']['type'] != 'camp':
            continue
        peak = bool(month and r['loc'] in PEAK_THREE_NIGHT_PLACES and kb.season(r['loc'], month).get('peak'))
        need = 3 if peak else 2
        add(f"min_nights_camp:{r['id']}", r['nights'] >= need, f"{r['nights']} nights, need {need}")

    for d in days:
        for l in d['legs']:
            if l['mode'] == 'road':
                add(f"road_cap:day{d['day']}", l['hours'] <= ROAD_CAP_H, f"{l['hours']}h road")

    sensitive = bool(brief.get('children_ages')) or brief.get('elders') or bool(brief.get('mobility_flags'))
    if sensitive:
        change_idx = [i for i in range(1, len(days)) if days[i]['location'] != days[i - 1]['location']]
        worst = max((sum(1 for c in change_idx if s <= c <= s + 6) for s in range(len(days))), default=0)
        add('location_changes_per_7_nights', worst <= MAX_CHANGES_PER_7, f'{worst} changes in the busiest 7-day window')

    problems = []
    for d in days:                      # a connection means consecutive flights on the same day
        problems += flight_connection_check(d['legs'])
    add('connection_buffers', not problems, '; '.join(problems))

    add('plan_b_every_day', all(d.get('plan_b') for d in days))
    add('human_touch_every_day', all(d.get('human_touch') for d in days))

    youngest = min(brief['children_ages']) if brief.get('children_ages') else None
    if youngest is not None:
        acts = {a['id']: a for a in research['options']['activities']}
        bad = [a for d in days for a in d['activities'] if acts.get(a, {}).get('min_age', 0) > youngest]
        add('activity_min_age', not bad, f'activities above youngest child age: {bad}')

    known_stays = {s['id'] for s in research['options']['stays']}
    known_acts = {a['id'] for a in research['options']['activities']}
    inv = [d['stay']['id'] for d in days if d['stay'] and d['stay']['id'] not in known_stays]
    inv += [a for d in days for a in d['activities'] if a not in known_acts]
    add('only_researched_options', not inv, f'not in research: {inv}')

    off = []
    for d in days:
        for l in d['legs']:
            true_h = supplier.get_transfer(l['from'], l['to'], l['mode'])['hours']
            if abs(true_h - l['hours']) > ROUTE_TOLERANCE_H:
                off.append((l['from'], l['to'], l['hours'], true_h))
    add('route_times_match_tool', not off, f'mismatches: {off}')

    return {'passed': all(c['passed'] for c in checks), 'checks': checks}
