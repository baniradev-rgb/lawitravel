"""MOCKED supplier layer. All names and prices are PLACEHOLDERS for development.
Swap this class for a real adapter (MCP server, DMC API or rate-sheet importer)
that exposes the same methods."""
import uuid
from ..schemas import SearchStaysInput


def _stay(id, name, country, region, type_, tier, nr, res, cit,
          min_age=0, valid_to='2027-12-31', vetted=True, notes=''):
    return dict(id=id, name=name, country=country, region=region, type=type_, tier=tier,
                rates={'non_resident': nr, 'resident': res, 'citizen': cit},
                min_age=min_age, valid_from='2026-01-01', valid_to=valid_to,
                vetted=vetted, notes=notes)

STAYS = [
    _stay('NBO-H1', 'Nairobi Boutique Hotel A (placeholder)', 'KE', 'Nairobi', 'hotel', 'value', 120, 72, 54),
    _stay('NBO-H2', 'Nairobi Boutique Hotel B (placeholder)', 'KE', 'Nairobi', 'hotel', 'balanced', 220, 132, 99),
    _stay('NBO-H3', 'Nairobi Boutique Hotel C (placeholder)', 'KE', 'Nairobi', 'hotel', 'premium', 380, 228, 171),
    _stay('LKP-C1', 'Laikipia Camp A (placeholder)', 'KE', 'Laikipia', 'camp', 'value', 260, 156, 117),
    _stay('LKP-C2', 'Laikipia Camp B (placeholder)', 'KE', 'Laikipia', 'camp', 'balanced', 420, 252, 189),
    _stay('LKP-C3', 'Laikipia Camp C (placeholder)', 'KE', 'Laikipia', 'camp', 'premium', 750, 450, 338, min_age=8),
    _stay('MARA-C1', 'Mara Tented Camp A (placeholder)', 'KE', 'Maasai Mara', 'camp', 'value', 300, 180, 135),
    _stay('MARA-C2', 'Mara Tented Camp B (placeholder)', 'KE', 'Maasai Mara', 'camp', 'balanced', 520, 312, 234, valid_to='2027-03-31'),
    _stay('MARA-C3', 'Mara Tented Camp C (placeholder)', 'KE', 'Maasai Mara', 'camp', 'premium', 900, 540, 405, min_age=12),
    _stay('DIA-B1', 'Diani Beach Hotel A (placeholder)', 'KE', 'Diani', 'beach', 'value', 140, 84, 63),
    _stay('DIA-B2', 'Diani Beach Hotel B (placeholder)', 'KE', 'Diani', 'beach', 'balanced', 240, 144, 108),
    _stay('DIA-B3', 'Diani Beach Hotel C (placeholder)', 'KE', 'Diani', 'beach', 'premium', 420, 252, 189),
    # Southern Africa samples (templates for these come later)
    _stay('CPT-H1', 'Cape Town Hotel A (placeholder)', 'ZA', 'Cape Town', 'hotel', 'balanced', 230, 170, 150),
    _stay('KRG-C1', 'Kruger Camp A (placeholder)', 'ZA', 'Kruger', 'camp', 'balanced', 380, 280, 250),
]

ACTIVITIES = [
    dict(id='ACT-NBO-KAREN', region='Nairobi', name='Nairobi highlights (placeholder)', price_pp=45, min_age=0, duration_h=4),
    dict(id='ACT-LKP-CONSERV', region='Laikipia', name='Conservancy visit (placeholder)', price_pp=60, min_age=0, duration_h=3),
    dict(id='ACT-LKP-WALK', region='Laikipia', name='Guided bush walk (placeholder)', price_pp=90, min_age=12, duration_h=2),
    dict(id='ACT-MARA-BALLOON', region='Maasai Mara', name='Balloon flight (placeholder)', price_pp=480, min_age=7, duration_h=3),
    dict(id='ACT-DIA-DHOW', region='Diani', name='Dhow trip (placeholder)', price_pp=55, min_age=0, duration_h=3),
]

# (origin, destination, mode) -> (hours, price per person USD). Route times must come
# from this table (a stand-in for a routing API), never from model memory.
TRANSFERS = {
    ('Nairobi', 'Laikipia', 'flight'): (1.0, 130),
    ('Laikipia', 'Maasai Mara', 'flight'): (1.0, 160),
    ('Maasai Mara', 'Nairobi', 'flight'): (1.0, 150),
    ('Nairobi', 'Maasai Mara', 'flight'): (1.0, 150),
    ('Nairobi', 'Diani', 'flight'): (1.0, 120),
    ('Nairobi', 'Laikipia', 'road'): (4.0, 60),
    ('Laikipia', 'Nairobi', 'road'): (4.0, 60),
    ('Nairobi', 'Maasai Mara', 'road'): (7.0, 70),   # too long for the 6h road cap
}


class SupplierError(Exception):
    pass


class SupplierMock:
    def __init__(self, fail_hold_on=(), fail_confirm_on=(), extra_stays=()):
        self.stays = {s['id']: s for s in list(STAYS) + list(extra_stays)}
        self.holds = {}
        self._by_key = {}
        self.fail_hold_on = set(fail_hold_on)
        self.fail_confirm_on = set(fail_confirm_on)

    def register_stays(self, stays):
        for s in stays:
            self.stays[s['id']] = s

    # ---- search ----
    def search_stays(self, inp: SearchStaysInput):
        out = []
        for s in self.stays.values():
            if s['country'] != inp.country or s['region'].lower() != inp.region.lower():
                continue
            if inp.check_out and s['valid_to'] < inp.check_out:
                continue   # rate not valid for the whole stay
            out.append(self._option(s, inp.rate_category))
        return out[:inp.max_results]

    def _option(self, s, category):
        return dict(id=s['id'], name=s['name'], region=s['region'], type=s['type'],
                    tier=s['tier'], vetted=s['vetted'], min_age=s['min_age'],
                    price_pp_night=s['rates'][category], price_currency='USD',
                    price_basis='per_person_per_night', rate_category=category,
                    valid_until=s['valid_to'], source_id=f"supplier:{s['id']}",
                    notes=s.get('notes', ''))

    def get_rate(self, stay_id, category):
        return self.stays[stay_id]['rates'][category]

    def stay_valid_to(self, stay_id):
        return self.stays[stay_id]['valid_to']

    def search_activities(self, region):
        return [dict(a, source_id=f"supplier:{a['id']}", valid_until='2027-12-31')
                for a in ACTIVITIES if a['region'].lower() == region.lower()]

    def get_activity(self, act_id):
        return next(a for a in ACTIVITIES if a['id'] == act_id)

    def get_transfer(self, origin, dest, mode):
        key = (origin, dest, mode)
        if key not in TRANSFERS:
            raise SupplierError(f'no route data for {key}')
        hours, price = TRANSFERS[key]
        return dict(origin=origin, dest=dest, mode=mode, hours=hours, price_pp=price,
                    source_id=f'supplier:route:{origin}-{dest}-{mode}')

    # ---- holds (state-changing: idempotent) ----
    def create_hold(self, supplier_ref, quote_id, idempotency_key):
        if idempotency_key in self._by_key:
            return self._by_key[idempotency_key]
        if supplier_ref in self.fail_hold_on:
            raise SupplierError(f'{supplier_ref} unavailable')
        hold = dict(hold_id=f'H-{uuid.uuid4().hex[:8]}', ref=supplier_ref,
                    quote_id=quote_id, status='held')
        self.holds[hold['hold_id']] = hold
        self._by_key[idempotency_key] = hold
        return hold

    def confirm_hold(self, hold_id):
        h = self.holds[hold_id]
        if h['ref'] in self.fail_confirm_on:
            raise SupplierError(f"{h['ref']} could not be confirmed")
        h['status'] = 'confirmed'
        return dict(h, voucher_id=f'V-{hold_id}')

    def cancel_hold(self, hold_id):
        h = self.holds[hold_id]
        if h['status'] != 'cancelled':
            h['status'] = 'cancelled'
        return h
