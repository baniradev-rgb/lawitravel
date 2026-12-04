"""Shows the point of PostgresSaver: the whole journey survives a process restart at every
pause (designer review, traveler YES, secure form, payment). Each stage opens a NEW pool and
graph, exactly like a redeploy or crash between messages.

    python scripts/demo_restart.py --embedded     # starts a throwaway Postgres (pip install pgserver)
    python scripts/demo_restart.py                # uses LAWI_DATABASE_URL and your key variables"""
import argparse, base64, os, sys, tempfile
import _common  # noqa: F401
ap = argparse.ArgumentParser(); ap.add_argument('--embedded', action='store_true'); args = ap.parse_args()
srv = None
if args.embedded:
    import pgserver
    srv = pgserver.get_server(tempfile.mkdtemp(prefix='lawi_demo_'), cleanup_mode='delete')
    os.environ.update(LAWI_DATABASE_URL=srv.get_uri(), LAWI_ENV='development',
                      LAWI_CHECKPOINT_AES_KEY=base64.b64encode(os.urandom(32)).decode(),
                      LAWI_VAULT_KEY=base64.b64encode(os.urandom(32)).decode())
from lawi.persistence import PgSettings, open_runtime, make_app, thread_id_for
from lawi.mock.supplier import SupplierMock
from lawi.mock.payments import PaymentSandbox

ANSWERS = ['Yes, continue', 'English', 'First safari', 'A calm, special week with big cats', 'big cats and migration, beach',
           '2026-07-10 to 2026-07-20', 'Fixed', '2 adults', '$9,000 per person', 'Tented camps', 'We are celebrating an anniversary',
           'US passport, I live in the US', 'Sam Carter, sam@example.com, evenings', 'Looks right']
PHONE = '+14155550100'
settings = PgSettings.from_env()
thread = thread_id_for(PHONE, 1, settings.thread_pepper)
sup, pay = SupplierMock(), PaymentSandbox()          # stand-ins for EXTERNAL systems that keep their own state
print('thread id (no phone number in it):', thread)

def process(label, fn, setup=False):
    with open_runtime(settings, setup=setup) as rt:        # a brand-new "process"
        app = make_app(rt, thread, sup, pay); out = fn(app, rt)
    print(f'[new process] {label}'); return out

def s1(app, rt):
    app.say('Hi', market='A', phone=PHONE)
    for a in ANSWERS: app.say(a)
    print('   paused at:', app.pending()['type'])
def s2(app, rt):
    print('   resumed; pending:', app.pending()['type'], '| brief adults =', app.state['trip_brief']['adults'])
    app.resume({'designer_approved': True}); print('   bot says:', app.last_reply()[:70], '...')
def s3(app, rt):
    app.say('yes'); print('   paused at:', app.pending()['type'])
def s4(app, rt):
    ref = rt.vault.put({'travelers': [{'full_name': n, 'nationality': 'US', 'passport_expiry': '2030-01-01'} for n in 'AB']})
    app.resume({'vault_ref': ref}); print('   graph only saw the vault ref; paused at:', app.pending()['type'])
def s5(app, rt):
    link = next(iter(pay.links)); payload, sig = pay.simulate_webhook(link, 'paid')
    app.resume({'payload': payload, 'signature': sig}); b = app.state['booking']
    print('   booking:', b['status'], '| vouchers:', len(b['vouchers'])); return b['id']

process('intake -> designer review', s1, setup=True)
process('designer approves', s2); process('traveler says YES', s3); process('traveler form via vault', s4)
bid = process('payment webhook arrives', s5)
with open_runtime(settings) as rt:
    print('booking row in Postgres:', rt.store.get(bid)['status'])
if srv: srv.cleanup()
