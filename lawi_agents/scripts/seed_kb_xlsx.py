"""Load the knowledge-base workbook (.xlsx) into Postgres. Safe replacement for a generic seed script.

    python scripts/seed_kb_xlsx.py lawi_travel_knowledge_base.xlsx --dry-run
    python scripts/seed_kb_xlsx.py lawi_travel_knowledge_base.xlsx

- Touches ONLY knowledge-base tables. Leads and handoffs are never read or changed.
- Each sheet present in the workbook replaces that table's rows, in one transaction (all or nothing).
- Rows without source_url and last_verified are refused (the bot quotes only verified facts).
- Uses LAWI_DATABASE_URL like the rest of the service. Run it by hand, not on every deploy:
  railway run python scripts/seed_kb_xlsx.py file.xlsx   (use the public database URL when running from your computer)
"""
import argparse, re, sys
import _common  # noqa: F401
from lawi.db_helpers import KB_TABLES
from lawi.persistence import PgSettings, make_pool

SHEETS = {'Destinations': 'destinations', 'Hotels & Lodges': 'hotels_and_lodges', 'Experiences': 'experiences',
          'Visa & Entry': 'visa_and_entry', 'Seasonal Tips': 'seasonal_tips', 'FAQ': 'faq',
          'Airport Transfers': 'airport_transfers', 'Airlines': 'airlines', 'Car Rentals': 'car_rentals'}
NEEDS_SOURCE = set(SHEETS.values()) - {'seasonal_tips'}
IGNORED = {'Leads Register', 'Handoffs Log'}


def read(path):
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    out = {}
    for ws in wb.worksheets:
        if ws.title in IGNORED: print(f'ignoring sheet {ws.title!r} (never loaded from a file)'); continue
        if ws.title not in SHEETS: print(f'skipping unrecognised sheet {ws.title!r}'); continue
        rows = ws.iter_rows(values_only=True)
        head = [re.sub(r'[\s-]+', '_', str(h).strip().lower()) if h is not None else None for h in next(rows, [])]
        recs = []
        for r in rows:
            d = {h: (v.date() if hasattr(v, 'date') else (str(v).strip() if isinstance(v, str) else v))
                 for h, v in zip(head, r) if h and v not in (None, '')}
            d = {k: (v or None) for k, v in d.items() if re.fullmatch(r'[a-z_]+', k) and k != 'id' or k == 'id'}
            if d: recs.append(d)
        if recs: out[SHEETS[ws.title]] = recs
    return out


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('xlsx'); ap.add_argument('--dry-run', action='store_true'); a = ap.parse_args()
    data = read(a.xlsx)
    bad = {t: [i + 2 for i, r in enumerate(rs) if not (r.get('source_url') and r.get('last_verified'))] for t, rs in data.items() if t in NEEDS_SOURCE}
    bad = {t: v for t, v in bad.items() if v}
    if bad: sys.exit('refusing to load unverified rows (sheet row numbers): ' + '; '.join(f'{t}: {v[:10]}' for t, v in bad.items()))
    for t, rs in data.items(): print(f'{t}: {len(rs)} rows')
    if a.dry_run or not data: sys.exit(0)
    pool = make_pool(PgSettings.from_env())
    try:
        with pool.connection() as conn:   # one transaction: commits at the end, rolls back on any error
            for t, rs in data.items():
                assert t in KB_TABLES
                conn.execute(f'delete from {t}')
                for r in rs:
                    cols = list(r)
                    conn.execute(f"insert into {t} ({', '.join(cols)}) values ({', '.join(['%s'] * len(cols))})", [r[c] for c in cols])
        print('loaded')
    finally:
        pool.close()
