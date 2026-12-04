"""Create or migrate all tables. Run once per deploy, before starting the app.

    python scripts/init_db.py            # uses LAWI_DATABASE_URL and the key variables
    python scripts/init_db.py --check    # verify only, change nothing (exit 1 if incomplete)

Needs a role that can CREATE tables (the migrator role in sql/roles.sql). The running app
uses a different role that cannot."""
import argparse, sys
import _common  # noqa: F401
from lawi.persistence import PgSettings, make_pool, ensure_schema, schema_status, ConfigError

ap = argparse.ArgumentParser(); ap.add_argument('--check', action='store_true'); args = ap.parse_args()
try:
    settings = PgSettings.from_env()
except ConfigError as e:
    print('Configuration error:', e); sys.exit(2)
pool = make_pool(settings)
try:
    pool.wait(timeout=15)
    if not args.check:
        ensure_schema(pool, settings); print('Schema created or already up to date.')
    st = schema_status(pool); print(st)
    sys.exit(0 if st['ok'] else 1)
finally:
    pool.close()
