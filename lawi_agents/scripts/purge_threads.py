"""Retention: remove stale conversation state. DRY RUN unless --apply is given.

    python scripts/purge_threads.py --days 90                  # show what would be deleted
    python scripts/purge_threads.py --days 90 --apply          # delete (keeps confirmed bookings)
    python scripts/purge_threads.py --days 90 --apply --include-confirmed
    python scripts/purge_threads.py --days 30 --prune-confirmed   # shrink history of confirmed trips
    python scripts/purge_threads.py --vault-days 400 --apply   # delete old traveler documents

Decide retention periods with your lawyer (data protection, tax and accounting rules differ
by country). Booking rows in lawi_bookings are financial records and are never touched here."""
import argparse, sys
import _common  # noqa: F401
from lawi.persistence import PgSettings, open_runtime, purge_threads, prune_history, stale_threads, thread_summary, ConfigError

ap = argparse.ArgumentParser()
ap.add_argument('--days', type=int, help='threads idle for more than this many days')
ap.add_argument('--apply', action='store_true'); ap.add_argument('--include-confirmed', action='store_true')
ap.add_argument('--prune-confirmed', action='store_true', help='keep only the latest checkpoint of idle confirmed trips')
ap.add_argument('--vault-days', type=int, help='delete vault entries older than this many days')
args = ap.parse_args()
try:
    settings = PgSettings.from_env()
except ConfigError as e:
    print('Configuration error:', e); sys.exit(2)
with open_runtime(settings) as rt:
    if args.days:
        for r in purge_threads(rt, args.days, apply=args.apply, include_confirmed=args.include_confirmed):
            print(f"{r['thread_id']}  last={r['last_activity']:%Y-%m-%d}  booking={r['booking_status']}  -> {r['action']}")
        if args.prune_confirmed:
            ids = [t for t, _ in stale_threads(rt.pool, args.days) if thread_summary(rt.saver, t)['confirmed']]
            print(f'prune candidates (confirmed, idle): {len(ids)}')
            if args.apply: print('pruned', prune_history(rt, ids))
    if args.vault_days:
        if rt.vault is None: print('LAWI_VAULT_KEY not set; skipping vault'); sys.exit(2)
        if args.apply: print('vault entries deleted:', rt.vault.purge_older_than(args.vault_days))
        else: print(f'dry run: would delete vault entries older than {args.vault_days} days (add --apply)')
    if not args.apply: print('\nDry run only. Nothing was changed.')
