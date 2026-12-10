"""Run the service locally with a FAKE WhatsApp: replies go to an in-memory outbox you can read at
/dev/outbox, so you can try the whole journey without Meta, a phone number or a public URL.

    python scripts/run_dev.py                 # in-memory state (lost on restart)
    python scripts/run_dev.py --pg            # throwaway embedded Postgres (pip install pgserver)
    python scripts/run_dev.py --mode full     # also enables the traveler form and payment webhook

Then, in another terminal:   python scripts/simulate_whatsapp.py"""
import argparse, atexit, base64, os, sys, tempfile
import _common  # noqa: F401

ap = argparse.ArgumentParser(); ap.add_argument('--port', type=int, default=8000)
ap.add_argument('--mode', choices=['referral', 'full'], default='referral'); ap.add_argument('--pg', action='store_true')
args = ap.parse_args()
os.environ.update(LAWI_DEV='1', LAWI_ENV='development', LAWI_MODE=args.mode, WHATSAPP_VERIFY_TOKEN='dev-verify',
                  WHATSAPP_APP_SECRET='dev-secret', LAWI_ADMIN_TOKEN='dev-admin-token-change-me-123456',
                  LAWI_FORM_SECRET='dev-form-secret-dev-form-secret-12345', LAWI_FORMS_BASE_URL=f'http://127.0.0.1:{args.port}/forms',
                  LAWI_PUBLIC_BASE_URL=f'http://127.0.0.1:{args.port}', LAWI_CORS_ORIGINS='http://localhost:8888')
if args.pg:
    import pgserver
    srv = pgserver.get_server(tempfile.mkdtemp(prefix='lawi_dev_'), cleanup_mode='delete'); atexit.register(srv.cleanup)
    os.environ.update(LAWI_DATABASE_URL=srv.get_uri(), LAWI_CHECKPOINT_AES_KEY=base64.b64encode(os.urandom(32)).decode(),
                      LAWI_VAULT_KEY=base64.b64encode(os.urandom(32)).decode())
    from lawi.persistence import PgSettings, make_pool, ensure_schema
    st = PgSettings.from_env(); pool = make_pool(st); ensure_schema(pool, st); pool.close()
    print('Embedded Postgres ready; schema created.')
print(f"""
Lawi dev server ({args.mode} mode) on http://127.0.0.1:{args.port}
  webhook secret : dev-secret          admin token : dev-admin-token-change-me-123456
  try the chat   : python scripts/simulate_whatsapp.py --url http://127.0.0.1:{args.port}
  designer tool  : LAWI_ADMIN_TOKEN=dev-admin-token-change-me-123456 python scripts/review_cli.py --url http://127.0.0.1:{args.port} queue
""")
import uvicorn
uvicorn.run('lawi.service.app:app_factory', factory=True, host='127.0.0.1', port=args.port, log_level='warning')
