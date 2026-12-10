"""Load the knowledge-base workbook (.xlsx) into Postgres.

    python scripts/seed_kb_xlsx.py lawi_travel_knowledge_base.xlsx --dry-run
    python scripts/seed_kb_xlsx.py lawi_travel_knowledge_base.xlsx
    python scripts/seed_kb_xlsx.py lawi_travel_knowledge_base.xlsx --only "FAQ,Visa & Entry"

What it does
- ONE workbook, nine knowledge-base tabs. Each tab present replaces that table's rows, all tabs in one transaction (all or nothing).
- The private tabs (Leads Register, Handoffs Log, Partner Terms - Hotels, Partner Terms - Cars) and the documentation tabs
  (README, Open Items, Change Log) are NEVER read. Commissions, contacts and leads cannot reach the database from a file.
- Workbook headers are mapped to database columns (ALIASES below) and every column is checked against sql/kb_schema.sql
  BEFORE anything is written, so a typo or a renamed header stops the run instead of failing halfway.
- Every row needs an id, a valid status (verified | needs_review | needs_approval | retired), and numbers/dates that parse.
  A row marked 'verified' also needs source_url (visa rows: official_url) and last_verified, and the source may not be lawitravel.com.
  Rows that are not 'verified' load fine but the bot ignores them unless LAWI_KB_STATUSES allows them.
- Uses LAWI_DATABASE_URL like the rest of the service (the app role is enough: it only needs insert and delete).
  Run it by hand, not on every deploy:  railway run python scripts/seed_kb_xlsx.py file.xlsx
  (use the public database URL when running from your computer). Run scripts/init_db.py first so the schema is current.
"""
import argparse, datetime as dt, re, sys
from collections import Counter
from pathlib import Path

import _common  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = ROOT / 'sql' / 'kb_schema.sql'

SHEETS = {'Destinations': 'destinations', 'Hotels & Lodges': 'hotels_and_lodges', 'Experiences': 'experiences',
          'Visa & Entry': 'visa_and_entry', 'Seasonal Tips': 'seasonal_tips', 'FAQ': 'faq',
          'Airport Transfers': 'airport_transfers', 'Airlines': 'airlines', 'Car Rentals': 'car_rentals'}
PRIVATE_SHEETS = {'Leads Register', 'Handoffs Log', 'Partner Terms - Hotels', 'Partner Terms - Cars'}
DOC_SHEETS = {'README', 'Open Items', 'Change Log'}
STATUSES = ('verified', 'needs_review', 'needs_approval', 'retired')

# workbook header -> database column (headers not listed are used as they are)
ALIASES = {
    'airport_transfers': {'operator': 'supplier', 'price_usd_one_way': 'price_one_way_usd'},
    'airlines': {'category': 'carrier_type', 'hub_airport': 'primary_hubs', 'booking_channel': 'booking_desk'},
    'car_rentals': {'company_name': 'provider_name', 'fleet_type': 'vehicle_model', 'daily_rate_usd_from': 'daily_rate_usd',
                    'insurance_policy': 'insurance_terms'},
}
# commercial columns: never loaded, even if someone pastes them into a knowledge-base tab
NEVER_LOAD = {'partner', 'partner_claimed', 'commission_note', 'partner_commission', 'contact', 'booking_link', 'agreement_confirmed'}
DATE_COLS = {'last_verified', 'last_updated', 'license_checked_on'}
NUM_COLS = {'price_from_usd_pp', 'price_one_way_usd', 'daily_rate_usd', 'deposit_usd', 'luggage_limit_kg'}


def norm_header(h):
    return re.sub(r'[\s-]+', '_', str(h).strip().lower()) if h is not None else None


def schema_columns(text=None):
    """{table: {column: {'required': bool}}} parsed from sql/kb_schema.sql (CREATE TABLE bodies plus ADD COLUMN statements)."""
    text = re.sub(r'--[^\n]*', '', text if text is not None else SCHEMA.read_text())
    cols = {}
    for m in re.finditer(r'create table if not exists (\w+)\s*\((.*?)\n\)\s*;', text, re.I | re.S):
        t, body, depth, cur, parts = m.group(1), m.group(2), 0, '', []
        for ch in body:
            depth += ch == '('; depth -= ch == ')'
            if ch == ',' and depth == 0: parts.append(cur); cur = ''
            else: cur += ch
        parts.append(cur)
        for p in parts:
            p = p.strip()
            if not p or re.match(r'(primary|foreign|unique|check|constraint)\b', p, re.I): continue
            name = p.split()[0]
            cols.setdefault(t, {})[name] = {'required': bool(re.search(r'not null', p, re.I)) and not re.search(r'\bdefault\b', p, re.I)}
    for m in re.finditer(r'alter table (\w+) add column if not exists (\w+)([^;]*);', text, re.I):
        t, name, rest = m.groups()
        cols.setdefault(t, {}).setdefault(name, {'required': False})
    return cols


def _cell(v):
    if isinstance(v, str): v = v.strip()
    if hasattr(v, 'date') and not isinstance(v, str): v = v.date() if hasattr(v, 'hour') else v
    return None if v in (None, '') else v


def derive(table, d):
    if table == 'car_rentals' and not d.get('driver_type'):
        t = (d.get('vehicle_model') or '').lower()
        d['driver_type'] = 'Self-drive' if 'self-drive' in t else ('With driver' if re.search(r'chauffeur|driver', t) else None)
    return d


def read_workbook(path):
    """-> (data {table: [row dict with database column names]}, notes [str]). Reads only the nine knowledge-base tabs."""
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    out, notes = {}, []
    for ws in wb.worksheets:
        if ws.title in PRIVATE_SHEETS: notes.append(f'ignored private sheet {ws.title!r} (never loaded from a file)'); continue
        if ws.title in DOC_SHEETS: continue
        if ws.title not in SHEETS: notes.append(f'skipped unrecognised sheet {ws.title!r}'); continue
        table, alias = SHEETS[ws.title], ALIASES.get(SHEETS[ws.title], {})
        rows = ws.iter_rows(values_only=True)
        head = [norm_header(h) for h in next(rows, [])]
        head = [alias.get(h, h) for h in head]
        recs = []
        for n, r in enumerate(rows, start=2):
            d = {h: _cell(v) for h, v in zip(head, r) if h}
            if not any(v is not None for v in d.values()): continue
            d['_row'] = n
            recs.append(derive(table, d))
        out[table] = recs
    return out, notes


def check(data, cols):
    """-> (errors, warnings). Nothing is written to the database unless errors is empty."""
    errors, warns = [], []
    for table, rows in data.items():
        known = cols.get(table)
        if not known: errors.append(f'{table}: table is not defined in sql/kb_schema.sql'); continue
        seen_cols = {k for r in rows for k in r if k != '_row'}
        dropped = sorted(seen_cols & NEVER_LOAD)
        if dropped: warns.append(f'{table}: commercial columns {dropped} are not loaded (keep them on the private tabs)')
        unknown = sorted(c for c in seen_cols - NEVER_LOAD if c not in known)
        if unknown: errors.append(f'{table}: columns not in the database schema: {unknown} (rename the header, add an alias in seed_kb_xlsx.py, or add the column to sql/kb_schema.sql)')
        if rows and 'status' not in seen_cols: warns.append(f'{table}: no status column; every row will load as needs_review')
        ids = Counter()
        for r in rows:
            n = r['_row']; where = f'{table} row {n}'
            rid = r.get('id')
            if not rid: errors.append(f'{where}: missing id'); 
            else:
                ids[str(rid).lower()] += 1
                if len(str(rid)) > 50: errors.append(f'{where}: id longer than 50 characters')
            for c, meta in known.items():
                if meta['required'] and r.get(c) is None and c in seen_cols | set(known): 
                    if c != 'id': errors.append(f'{where}: required column {c} is empty')
            st = str(r.get('status') or 'needs_review').lower()
            if st not in STATUSES: errors.append(f'{where}: status {r.get("status")!r} is not one of {STATUSES}')
            for c in NUM_COLS & set(r):
                if r[c] is not None:
                    try: r[c] = float(str(r[c]).replace(',', '').replace('$', ''))
                    except ValueError: errors.append(f'{where}: {c} must be a number (got {r[c]!r}); put words in price_note')
            for c in DATE_COLS & set(r):
                v = r[c]
                if v is None: continue
                if isinstance(v, dt.date): continue
                try: r[c] = dt.date.fromisoformat(str(v)[:10])
                except ValueError: errors.append(f'{where}: {c} must be a date like 2026-12-10 (got {v!r})')
            src = r.get('source_url') or (r.get('official_url') if table == 'visa_and_entry' else None)
            if src and 'lawitravel.com' in str(src).lower():
                (errors if st == 'verified' else warns).append(f'{where}: source is lawitravel.com itself, which is not a source')
            if st == 'verified':
                if not src: errors.append(f'{where}: verified rows need a source_url' + (' (or official_url)' if table == 'visa_and_entry' else ''))
                if not r.get('last_verified'): errors.append(f'{where}: verified rows need last_verified')
            r['status'] = st
        for k, c in ids.items():
            if c > 1: errors.append(f'{table}: duplicate id {k!r}')
    return errors, warns


def db_rows(data, cols):
    """Rows ready for insertion: private columns, helper keys and columns the table does not have are removed."""
    out = {}
    for table, rows in data.items():
        keep = set(cols[table]) - NEVER_LOAD
        out[table] = [{k: v for k, v in r.items() if k in keep} for r in rows]
    return out


def summary(data):
    lines = []
    for t, rows in data.items():
        c = Counter(r.get('status') for r in rows)
        lines.append(f'{t}: {len(rows)} rows  ' + ', '.join(f'{k}={v}' for k, v in sorted(c.items())))
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('xlsx'); ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--only', help='comma-separated sheet names to load, for example "FAQ,Visa & Entry"')
    a = ap.parse_args(argv)
    data, notes = read_workbook(a.xlsx)
    if a.only:
        want = {s.strip() for s in a.only.split(',') if s.strip()}; bad = want - set(SHEETS)
        if bad: sys.exit(f'unknown sheet(s) in --only: {sorted(bad)}; choose from {sorted(SHEETS)}')
        data = {t: r for t, r in data.items() if t in {SHEETS[s] for s in want}}
    cols = schema_columns()
    errors, warns = check(data, cols)
    for n in notes: print(n)
    for w in warns: print('warning:', w)
    if errors:
        print('refusing to load; fix these first:'); [print('  -', e) for e in errors[:40]]
        if len(errors) > 40: print(f'  ... and {len(errors) - 40} more')
        sys.exit(1)
    for line in summary(data): print(line)
    hidden = sum(1 for rows in data.values() for r in rows if r['status'] != 'verified')
    if hidden: print(f'note: {hidden} rows are not "verified"; the bot ignores them unless LAWI_KB_STATUSES includes their status.')
    if a.dry_run or not data: print('dry run: nothing written' if a.dry_run else 'nothing to load'); return 0
    rows = db_rows(data, cols)
    from lawi.persistence import PgSettings, make_pool
    from lawi.db_helpers import KB_TABLES
    pool = make_pool(PgSettings.from_env())
    try:
        with pool.connection() as conn:      # one transaction: commits at the end, rolls back on any error
            for t, rs in rows.items():
                assert t in KB_TABLES
                conn.execute(f'delete from {t}')
                for r in rs:
                    c = list(r)
                    conn.execute(f"insert into {t} ({', '.join(c)}) values ({', '.join(['%s'] * len(c))})", [r[k] for k in c])
        print('loaded')
    finally:
        pool.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
