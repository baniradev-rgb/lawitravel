"""Research agent: turns a Trip Brief into a grounded shortlist. Every price, date and
rule carries a source_id. Supplier text is scanned as untrusted data."""
from datetime import datetime
from .schemas import SearchStaysInput
from .rates import resident_rate_check
from .planner import choose_template, template_regions, template_legs, TEMPLATES
from .ratesheet import load_rate_sheet
from .security import scan_untrusted
from .util import brief_sig, travel_month, add_days

# Interests the current templates cannot deliver. The designer must see these; the system
# never pretends to cover them.
UNSUPPORTED = ['gorilla', 'chimp', 'primate', 'kilimanjaro', 'cape town', 'winelands',
               'victoria falls', 'okavango', 'serengeti']


def run_research(brief, market, supplier, kb, ratesheets=(), now=None):
    now = now or datetime(2026, 12, 2, 9, 0)
    flags, gaps = [], []
    category, f = resident_rate_check(brief, 'KE', market); flags += f
    key = choose_template(brief, market)
    regions = template_regions(key)
    for path in ratesheets:
        stays, rs_flags = load_rate_sheet(path)
        supplier.register_stays(stays); flags += rs_flags
    nights = sum(s[2] for s in TEMPLATES[key]['segments'])
    check_in = brief.get('start_date')
    check_out = brief.get('end_date') or add_days(check_in, nights)
    month = travel_month(brief)
    if not check_in:
        flags.append('dates_not_fixed')

    stays, activities = [], []
    for region in regions:
        found = supplier.search_stays(SearchStaysInput(
            country='KE', region=region, check_in=check_in, check_out=check_out,
            adults=brief.get('adults') or 1, children_ages=brief.get('children_ages') or [],
            rate_category=category))
        if not found:
            gaps.append(f'no stays available in {region}')
        for o in found:
            bad, safe = scan_untrusted(o.get('notes', ''))
            if bad: flags.append(f"injection_suspected:{o['id']}")
            o['notes'] = safe
            stays.append(o)
        activities += supplier.search_activities(region)

    transfers = [dict(supplier.get_transfer(*leg)) for leg in template_legs(key)]
    season_notes = [dict(kb.season(r, month), region=r) for r in regions]
    if any('migration' in i for i in brief.get('interests', [])) and month and not (7 <= month <= 10):
        flags.append('migration_off_season')
    for i in brief.get('interests', []):
        for kw in UNSUPPORTED:
            if kw in i:
                flags.append(f'unsupported_interest:{kw}')
                gaps.append(f'no template or supply yet for {kw}; designer to advise')
                if kw in ('gorilla', 'chimp', 'primate') and (brief.get('children_ages') or []):
                    flags.append('min_age_rules_apply')
    rules = [kb.park_rules(r, category) for r in regions if r in ('Maasai Mara', 'Laikipia')]
    entry = kb.entry_requirements(brief.get('passports', []), 'KE')
    return {'options': {'stays': stays, 'activities': activities, 'transfers': transfers},
            'template': key, 'rate_category': category, 'season_notes': season_notes,
            'park_rules': rules, 'entry_requirements': entry, 'gaps': gaps,
            'flags': sorted(set(flags)), 'brief_sig': brief_sig(brief), 'built_at': now.isoformat()}
