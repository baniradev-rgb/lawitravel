"""Designer console in the terminal.

    export LAWI_API_URL=https://api.lawitravel.com LAWI_ADMIN_TOKEN=...
    python scripts/review_cli.py queue                    # what needs a person
    python scripts/review_cli.py show THREAD_ID           # plan, estimate, flags, recent messages
    python scripts/review_cli.py approve THREAD_ID [notes]
    python scripts/review_cli.py reject  THREAD_ID notes  # sends the planner back; the note 'value' asks for the value tier
    python scripts/review_cli.py reply THREAD_ID text...  # a person writes to the traveler
    python scripts/review_cli.py resolve THREAD_ID        # hand the conversation back to the assistant
    python scripts/review_cli.py leads | retry LEAD_ID"""
import argparse, os, sys
import _common  # noqa: F401
import httpx
from lawi.service import cli

ap = argparse.ArgumentParser(add_help=False); ap.add_argument('--url', default=os.getenv('LAWI_API_URL', 'http://127.0.0.1:8000'))
ap.add_argument('--token', default=os.getenv('LAWI_ADMIN_TOKEN', '')); known, rest = ap.parse_known_args()
if not known.token: print('Set LAWI_ADMIN_TOKEN (or --token).'); sys.exit(2)
try:
    with httpx.Client(base_url=known.url, headers={'Authorization': f'Bearer {known.token}'}, timeout=20) as client:
        sys.exit(cli.run(rest, client))
except httpx.TransportError:
    print(f'Cannot reach {known.url}. Is the service running, and is the URL right?'); sys.exit(3)
