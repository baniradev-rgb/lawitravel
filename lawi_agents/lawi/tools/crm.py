"""In-memory CRM mock. Replace with a HubSpot/Zoho MCP server; keep the interface."""
import copy

PREFIX_CURRENCY = {'+254': 'KES', '+27': 'ZAR', '+255': 'TZS', '+256': 'UGX',
                   '+250': 'RWF', '+260': 'ZMW', '+44': 'GBP', '+1': 'USD'}


def detect_currency(phone):
    for prefix in sorted(PREFIX_CURRENCY, key=len, reverse=True):
        if (phone or '').startswith(prefix):
            return PREFIX_CURRENCY[prefix]
    return 'USD'


class CRM:
    def __init__(self):
        self._profiles, self._briefs = {}, {}

    def get_profile(self, phone):
        return copy.deepcopy(self._profiles.get(phone))

    def upsert_brief(self, phone, brief):
        self._briefs[phone] = copy.deepcopy(brief)
        self._profiles.setdefault(phone, {})['last_brief_at'] = 'now'
        return {'ok': True}

    def get_brief(self, phone):
        return copy.deepcopy(self._briefs.get(phone))
