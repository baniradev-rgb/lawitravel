"""Rate-sheet importer: loads a DMC or supplier CSV into the supplier data shape.
Validates every row, sanitises free text (supplier files are untrusted data)."""
import csv
from datetime import date
from .security import scan_untrusted

COLUMNS = ['id', 'name', 'country', 'region', 'type', 'tier', 'nr_usd', 'res_usd',
           'cit_usd', 'min_age', 'valid_from', 'valid_to', 'vetted', 'notes']


class RateSheetError(ValueError):
    pass


def load_rate_sheet(path):
    errors, stays, flags = [], [], []
    with open(path, newline='', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise RateSheetError(f'missing columns: {missing}')
        for n, row in enumerate(reader, start=2):
            try:
                nr, res, cit = float(row['nr_usd']), float(row['res_usd']), float(row['cit_usd'])
                vf, vt = date.fromisoformat(row['valid_from']), date.fromisoformat(row['valid_to'])
                if vt < vf: raise ValueError('valid_to before valid_from')
                if not (cit <= res <= nr): raise ValueError('rates should satisfy citizen <= resident <= non_resident')
                if row['tier'] not in ('value', 'balanced', 'premium'): raise ValueError('bad tier')
                suspicious, notes = scan_untrusted(row['notes'])
                if suspicious: flags.append(f"injection_suspected:{row['id']}")
                stays.append(dict(id=row['id'], name=row['name'], country=row['country'],
                    region=row['region'], type=row['type'], tier=row['tier'],
                    rates={'non_resident': nr, 'resident': res, 'citizen': cit},
                    min_age=int(row['min_age'] or 0), valid_from=row['valid_from'],
                    valid_to=row['valid_to'], vetted=row['vetted'].lower() == 'true',
                    notes=notes, source='ratesheet:' + path.split('/')[-1]))
            except (ValueError, KeyError) as e:
                errors.append(f'row {n}: {e}')
    if errors:
        raise RateSheetError('; '.join(errors))
    return stays, flags
