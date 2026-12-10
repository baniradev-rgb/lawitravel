"""Load knowledge base rows from CSV files into Postgres (idempotent per id for tables with text ids).

    python scripts/load_kb.py hotels_and_lodges data/hotels.csv
    python scripts/load_kb.py airlines data/airlines.csv --dry-run

CSV headers must match the column names in sql/kb_schema.sql. Only whitelisted tables are accepted.
Every row must carry source_url and last_verified: the bot quotes only what is verified."""
import argparse, csv, sys
import _common  # noqa: F401
from lawi.db_helpers import PgDb, KB_TABLES
from lawi.persistence import PgSettings, make_pool

ap = argparse.ArgumentParser(); ap.add_argument('table'); ap.add_argument('csv'); ap.add_argument('--dry-run', action='store_true')
a = ap.parse_args()
if a.table not in KB_TABLES: sys.exit(f'unknown table {a.table}; choose from {sorted(KB_TABLES)}')
rows = [{k: (v.strip() or None) for k, v in r.items() if k} for r in csv.DictReader(open(a.csv, newline='', encoding='utf-8'))]
missing = [i + 2 for i, r in enumerate(rows) if a.table not in ('faq',) and not (r.get('source_url') and r.get('last_verified'))]
if missing and a.table not in ('seasonal_tips',): sys.exit(f'rows without source_url or last_verified (CSV lines {missing[:10]}): refusing to load unverified data')
print(f'{len(rows)} rows for {a.table}')
if a.dry_run: sys.exit(0)
pool = make_pool(PgSettings.from_env())
try:
    db = PgDb(pool)
    for r in rows: db.kb_insert(a.table, r)
    print('loaded')
finally:
    pool.close()
