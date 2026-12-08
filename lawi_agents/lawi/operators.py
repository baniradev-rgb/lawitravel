"""Registry of licensed partner operators. In referral mode the traveler is connected to one
of these; the operator confirms prices and availability and takes the booking."""
import hashlib, json, os
from dataclasses import dataclass, field
from datetime import date

KNOWN_TAGS = ['migration', 'gorilla', 'beach', 'family', 'honeymoon', 'culture', 'weekend', 'mountain']
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class RegistryError(RuntimeError):
    pass


@dataclass
class Operator:
    id: str
    name: str
    countries: list
    license_no: str
    license_expires: str
    whatsapp: str = ''
    email: str = ''
    specialties: list = field(default_factory=list)
    active: bool = True
    sample: bool = False


class OperatorRegistry:
    def __init__(self, operators):
        self.operators = list(operators)

    @classmethod
    def from_file(cls, path):
        with open(path, encoding='utf-8') as f:
            return cls([Operator(**o) for o in json.load(f)['operators']])

    def get(self, op_id):
        return next((o for o in self.operators if o.id == op_id), None)

    def eligible(self, countries, today: date):
        return [o for o in self.operators
                if o.active and set(countries) <= set(o.countries) and date.fromisoformat(o.license_expires) >= today]

    def choose(self, brief, countries, today: date, seed: str = ''):
        """Best specialty match among licensed, active operators covering the countries.
        Ties are broken by a stable hash of `seed`, which spreads leads fairly and is repeatable."""
        el = self.eligible(countries, today)
        if not el:
            return None
        text = ' '.join(brief.get('interests', []) + [brief.get('traveler_type') or '']).lower()
        wants = {t for t in KNOWN_TAGS if t in text}
        score = lambda o: len(set(o.specialties) & wants)
        top = max(score(o) for o in el)
        cands = sorted((o for o in el if score(o) == top), key=lambda o: o.id)
        return cands[int(hashlib.sha256(seed.encode()).hexdigest()[:8], 16) % len(cands)]

    def validate(self, production: bool, today: date = None):
        today = today or date.today()
        errors = []
        if not self.operators:
            errors.append('no operators configured')
        for o in self.operators:
            if production and o.sample:
                errors.append(f'{o.id}: sample operator in production')
            if o.active and not (o.email or o.whatsapp):
                errors.append(f'{o.id}: needs an email or WhatsApp contact for referrals')
            if o.active and date.fromisoformat(o.license_expires) < today:
                errors.append(f'{o.id}: licence expired {o.license_expires}')
        if errors:
            raise RegistryError('; '.join(errors))


def default_registry():
    raw = os.getenv('LAWI_OPERATORS_JSON')          # Railway-friendly: the whole registry as one secret variable
    if raw:
        try:
            return OperatorRegistry([Operator(**o) for o in json.loads(raw)['operators']])
        except (ValueError, KeyError, TypeError) as e:
            raise RegistryError(f'LAWI_OPERATORS_JSON is not a valid registry: {type(e).__name__}')
    path = os.getenv('LAWI_OPERATORS_FILE')
    for p in ([path] if path else []) + [os.path.join(ROOT, 'data', 'operators.json'), os.path.join(ROOT, 'data', 'operators.TEMPLATE.json')]:
        if p and os.path.exists(p):
            return OperatorRegistry.from_file(p)
    return OperatorRegistry([])
