"""Pretend to be a traveler on WhatsApp against a dev server (scripts/run_dev.py). Messages are signed
exactly like Meta's webhooks, so this exercises the real signature check, dedupe and queues.

    python scripts/simulate_whatsapp.py                         # interactive
    python scripts/simulate_whatsapp.py --script chat.txt       # one message per line
Special lines:  /queue  /show  /approve [notes]  /reject [notes]  /leads   (act as the designer)"""
import argparse, json, os, sys, time
import _common  # noqa: F401
import httpx
from lawi.service.whatsapp import build_text_payload, sign_payload
from lawi.service import cli

ap = argparse.ArgumentParser(); ap.add_argument('--url', default='http://127.0.0.1:8000'); ap.add_argument('--phone', default='+14155550100')
ap.add_argument('--secret', default='dev-secret'); ap.add_argument('--admin-token', default=os.getenv('LAWI_ADMIN_TOKEN', 'dev-admin-token-change-me-123456'))
ap.add_argument('--script'); ap.add_argument('--ad-source', help='simulate a click-to-WhatsApp ad with this source_id')
args = ap.parse_args()
http = httpx.Client(base_url=args.url, timeout=15); admin = httpx.Client(base_url=args.url, headers={'Authorization': f'Bearer {args.admin_token}'}, timeout=15)
digits = args.phone.lstrip('+')
try:
    seen = len(http.get('/dev/outbox', params={'to': args.phone}).json()['items'])
except (httpx.TransportError, ValueError, KeyError):
    print(f'Cannot reach a dev server at {args.url} (start one with: python scripts/run_dev.py).'); sys.exit(3)

def thread_id():
    items = admin.get('/admin/queue').json()['items']
    return items[0]['thread_id'] if items else None

def show_new():
    global seen
    for _ in range(12):                      # replies are produced in the background: wait until they settle
        time.sleep(0.25); items = http.get('/dev/outbox', params={'to': args.phone}).json()['items']
        if len(items) > seen: time.sleep(0.4); items = http.get('/dev/outbox', params={'to': args.phone}).json()['items']; break
    for m in items[seen:]:
        print(f"  bot: {m['body']}" + (f"   [buttons: {' | '.join(m['options'])}]" if m['options'] else ''))
    seen = len(items)

def handle(line):
    if line.startswith('/'):
        cmd, *rest = line[1:].split(' ', 1); tid = thread_id()
        argv = {'queue': ['queue'], 'leads': ['leads'], 'show': ['show', tid or ''], 'approve': ['approve', tid or '', *rest], 'reject': ['reject', tid or '', *rest]}.get(cmd)
        if argv is None: print('  unknown command'); return
        cli.run(argv, admin, lambda s: print('  designer> ' + s.replace('\n', '\n  designer> '))); show_new(); return
    body = json.dumps(build_text_payload(digits, line, f'wamid.sim.{time.time_ns()}', referral={'source_id': args.ad_source} if args.ad_source else None)).encode()
    r = http.post('/webhooks/whatsapp', content=body, headers={'x-hub-signature-256': sign_payload(body, args.secret)})
    if r.status_code != 200: print('  server said', r.status_code, r.text); return
    show_new()

lines = (l.rstrip('\n') for l in open(args.script)) if args.script else iter(lambda: input('you: '), None)
try:
    for line in lines:
        if not line.strip(): continue
        if args.script: print('you:', line)
        handle(line)
except (EOFError, KeyboardInterrupt):
    pass
