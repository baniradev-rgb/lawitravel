import hashlib, json
from datetime import date, timedelta

_SIG_FIELDS = ['interests', 'start_date', 'end_date', 'season', 'adults', 'children_ages',
               'mobility_flags', 'elders', 'budget_pp', 'currency', 'style', 'passports',
               'residence', 'citizenship_in_destination']
MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august',
          'september', 'october', 'november', 'december']

def brief_sig(brief):
    """Hash of the fields that change the trip. Changing any invalidates research, plan, quote."""
    return hashlib.sha256(json.dumps({k: brief.get(k) for k in _SIG_FIELDS}, sort_keys=True,
                                     default=str).encode()).hexdigest()[:12]

def travel_month(brief):
    if brief.get('start_date'):
        return int(brief['start_date'][5:7])
    low = (brief.get('season') or '').lower()
    for i, m in enumerate(MONTHS, 1):
        if m in low:
            return i
    return None

def add_days(iso, n):
    return (date.fromisoformat(iso) + timedelta(days=n)).isoformat() if iso else None
