"""PostgresSaver and friends, tested against a real Postgres: durability across restarts,
idempotency, concurrency, encryption at rest, privacy of traveler data, retention, roles."""
import json, os, subprocess, sys, threading
import psycopg, pytest
from datetime import datetime, timedelta, timezone

from lawi.persistence import (PgSettings, ConfigError, open_runtime, make_pool, ensure_schema, schema_status,
                              thread_id_for, make_app, purge_threads, prune_history, stale_threads, DEV_PEPPER)
from lawi.mock.supplier import SupplierMock
from lawi.mock.payments import PaymentSandbox
from lawi.booking import BookingWorkflow
from lawi.booking_store import PgBookingStore, PgEncryptedVault
from eval.cases import approved_booking_setup
from .test_graph_e2e import run_intake
from .test_intake import ANSWERS_A

CK, VK = os.urandom(32), os.urandom(32)
MARKER = 'ZX7654321'                                   # a recognisable passport-like string
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def settings(url, encrypted=True, **kw):
    return PgSettings(url=url, pool_min=1, pool_max=12, checkpoint_key=CK if encrypted else None,
                      vault_key=VK, thread_pepper=b'p' * 32, **kw)


def stage(st, thread, sup, pay, fn, setup=False):
    """One 'process lifetime': fresh pool, saver, store and graph, then closed."""
    with open_runtime(st, setup=setup) as rt:
        return fn(make_app(rt, thread, sup, pay, mode='full'), rt)


def travelers():
    return {'travelers': [{'full_name': n, 'nationality': 'US', 'passport_expiry': '2030-01-01', 'passport_number': MARKER}
                          for n in ('A', 'B')]}


def run_booking(st, thread='T-flow', form='vault', sup=None, pay=None):
    """Whole journey, restarting the 'process' between every pause."""
    sup, pay = sup or SupplierMock(), pay or PaymentSandbox()
    def s1(app, rt): run_intake(app, ANSWERS_A); assert app.pending()['type'] == 'designer_review'
    def s2(app, rt): assert app.pending()['type'] == 'designer_review'; app.resume({'designer_approved': True})
    def s3(app, rt): assert 'Reply YES' in app.last_reply(); app.say('yes'); assert app.pending()['type'] == 'traveler_form'
    def s4(app, rt):
        assert app.pending()['type'] == 'traveler_form'
        app.resume({'vault_ref': rt.vault.put(travelers())} if form == 'vault' else travelers())
        assert app.pending()['type'] == 'await_payment'
    def s5(app, rt):
        link = next(iter(pay.links)); payload, sig = pay.simulate_webhook(link, 'paid')
        app.resume({'payload': payload, 'signature': sig}); return app.state['booking']
    stage(st, thread, sup, pay, s1, setup=True)
    for fn in (s2, s3, s4): stage(st, thread, sup, pay, fn)
    return stage(st, thread, sup, pay, s5), sup, pay


def contains(url, needle: str) -> dict:
    """Which tables hold this string (as raw text or bytes)?"""
    b = needle.encode(); hits = {}
    with psycopg.connect(url, autocommit=True) as c:
        q = {'checkpoint_writes': ('select count(*) from checkpoint_writes where position(%s::bytea in blob) > 0', (b,)),
             'checkpoint_blobs': ('select count(*) from checkpoint_blobs where position(%s::bytea in blob) > 0', (b,)),
             'checkpoints': ("select count(*) from checkpoints where checkpoint::text like %s or metadata::text like %s", (f'%{needle}%',) * 2),
             'lawi_bookings': ('select count(*) from lawi_bookings where record::text like %s', (f'%{needle}%',)),
             'lawi_vault': ('select count(*) from lawi_vault where position(%s::bytea in ciphertext) > 0', (b,))}
        for t, (sql, args) in q.items():
            hits[t] = c.execute(sql, args).fetchone()[0]
    return hits


# ---------------------------------------------------------------- schema and settings
def test_setup_is_idempotent_and_status_reports_ok(pg_url):
    st = settings(pg_url)
    with open_runtime(st, setup=True) as rt:
        ensure_schema(rt.pool, st); ensure_schema(rt.pool, st)
        s = schema_status(rt.pool)
    assert s['ok'] and s['vault_table'] and s['checkpoint_migration_version'] is not None

def test_status_detects_a_missing_schema(pg_url):
    pool = make_pool(settings(pg_url))
    try:
        s = schema_status(pool)
    finally:
        pool.close()
    assert not s['ok'] and 'checkpoints' in s['missing']

def test_concurrent_deploys_do_not_race_on_migrations(pg_url):
    st = settings(pg_url); pool = make_pool(st); errors = []
    def go():
        try: ensure_schema(pool, st)
        except Exception as e: errors.append(e)
    ts = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in ts]; [t.join() for t in ts]
    ok = schema_status(pool)['ok']; pool.close()
    assert not errors and ok

def test_thread_ids_hide_the_phone_number_and_are_stable():
    pep = b'a' * 32
    t1 = thread_id_for('+254712345678', 1, pep)
    assert t1 == thread_id_for('+254712345678', 1, pep) and '254712345678' not in t1 and t1.startswith('wa-')
    assert t1 != thread_id_for('+254712345678', 2, pep)               # a new trip is a new thread
    assert t1 != thread_id_for('+254712345679', 1, pep) and t1 != thread_id_for('+254712345678', 1, b'b' * 32)

def test_production_settings_are_strict(monkeypatch):
    base = dict(url='postgresql://u:p@h/db?sslmode=require', checkpoint_key=CK, vault_key=VK, thread_pepper=b'p' * 32, production=True)
    PgSettings(**base).validate()
    with pytest.raises(ConfigError): PgSettings(**{**base, 'url': 'postgresql://u:p@h/db'}).validate()      # no sslmode
    with pytest.raises(ConfigError): PgSettings(**{**base, 'thread_pepper': DEV_PEPPER}).validate()
    with pytest.raises(ConfigError): PgSettings(**{**base, 'vault_key': CK}).validate()                     # reused key
    monkeypatch.setenv('LAWI_DATABASE_URL', 'postgresql://u:p@h/db?sslmode=require'); monkeypatch.setenv('LAWI_ENV', 'production')
    with pytest.raises(ConfigError): PgSettings.from_env()                                                  # keys missing
    monkeypatch.setenv('LAWI_CHECKPOINT_AES_KEY', 'not base64!!')
    with pytest.raises(ConfigError): PgSettings.from_env()

# ---------------------------------------------------------------- durability
def test_conversation_survives_a_process_restart_at_the_designer_interrupt(pg_url):
    st, sup, pay = settings(pg_url), SupplierMock(), PaymentSandbox()
    stage(st, 'T1', sup, pay, lambda app, rt: run_intake(app, ANSWERS_A), setup=True)
    def after(app, rt):
        p = app.pending()
        assert p['type'] == 'designer_review' and app.state['trip_brief']['adults'] == 2
        app.resume({'designer_approved': True}); return app.last_reply()
    assert 'Reply YES' in stage(st, 'T1', sup, pay, after)

def test_full_booking_across_a_restart_at_every_pause_point(pg_url):
    st = settings(pg_url)
    booking, sup, pay = run_booking(st)
    assert booking['status'] == 'confirmed' and booking['vouchers']
    assert all(h['status'] == 'confirmed' for h in sup.holds.values())
    with open_runtime(st) as rt:
        rec = rt.store.get(booking['id'])
        assert rec['status'] == 'confirmed' and rt.store.by_key(rec['key']) == rec['id']       # the booking row is in Postgres too

def test_threads_are_isolated(pg_url):
    st, sup, pay = settings(pg_url), SupplierMock(), PaymentSandbox()
    stage(st, 'T-a', sup, pay, lambda app, rt: run_intake(app, ANSWERS_A), setup=True)
    def other(app, rt): app.say('Hi', market='B', phone='+14155550100'); return app.state, app.pending()
    state, pending = stage(st, 'T-b', sup, pay, other)
    assert pending is None and state.get('market') == 'B' and not state.get('trip_brief', {}).get('adults')

def test_idempotent_start_survives_a_restart(pg_url):
    st = settings(pg_url); sup, pay, q, ap, b = approved_booking_setup()
    from datetime import date
    def start():
        with open_runtime(st, setup=True) as rt:
            wf = BookingWorkflow(sup, pay, store=rt.store, vault=rt.vault)
            return wf.start(q, ap, [], 'restart-key-0000-0001', b['start_date'], date(2026, 12, 2))
    r1 = start(); n = len(sup.holds); r2 = start()
    assert r1['id'] == r2['id'] and len(sup.holds) == n

def test_concurrent_webhooks_confirm_exactly_once(pg_url):
    st = settings(pg_url); sup, pay, q, ap, b = approved_booking_setup()
    from datetime import date
    calls = []; orig = sup.confirm_hold
    sup.confirm_hold = lambda hid: (calls.append(hid), orig(hid))[1]
    with open_runtime(st, setup=True) as rt:
        wf = BookingWorkflow(sup, pay, store=rt.store, vault=rt.vault)
        rec = wf.start(q, ap, [], 'race-key-0000-000001', b['start_date'], date(2026, 12, 2))
        rec = wf.submit_traveler_data(rec['id'], {'vault_ref': rt.vault.put(travelers())})
        payload, sig = pay.simulate_webhook(rec['payment']['link_id'], 'paid'); results = []
        def hit(): results.append(wf.handle_payment_webhook(rec['id'], payload, sig)['status'])
        ts = [threading.Thread(target=hit) for _ in range(4)]; [t.start() for t in ts]; [t.join() for t in ts]
        assert results == ['confirmed'] * 4 and len(calls) == len(rec['holds']) == len(set(calls))

# ---------------------------------------------------------------- privacy and encryption
def test_vault_ref_keeps_passport_data_out_of_every_checkpoint_table(pg_url):
    run_booking(settings(pg_url, encrypted=False), form='vault')
    hits = contains(pg_url, MARKER)
    assert hits['checkpoint_writes'] == hits['checkpoint_blobs'] == hits['checkpoints'] == hits['lawi_bookings'] == 0
    assert hits['lawi_vault'] == 0                                      # and the vault holds only ciphertext

def test_inline_form_data_reaches_checkpoints_unless_encrypted_which_is_why_vault_refs_exist(pg_url):
    run_booking(settings(pg_url, encrypted=False), form='inline')
    leaked = contains(pg_url, MARKER)
    assert leaked['checkpoint_writes'] > 0, 'resume payloads are persisted by the checkpointer'
    with psycopg.connect(pg_url, autocommit=True) as c:
        c.execute('drop schema public cascade'); c.execute('create schema public')
    run_booking(settings(pg_url, encrypted=True), form='inline')
    assert contains(pg_url, MARKER)['checkpoint_writes'] == 0           # encryption at rest closes the leak

def test_checkpoints_are_encrypted_and_wrong_key_cannot_read(pg_url):
    st, sup, pay = settings(pg_url), SupplierMock(), PaymentSandbox()
    stage(st, 'T-enc', sup, pay, lambda app, rt: run_intake(app, ANSWERS_A), setup=True)
    for needle in ('Sam Carter', 'sam@example.com'):
        h = contains(pg_url, needle); assert h['checkpoint_writes'] == h['checkpoint_blobs'] == h['checkpoints'] == 0
    other = PgSettings(url=pg_url, pool_min=1, pool_max=4, checkpoint_key=os.urandom(32), vault_key=VK, thread_pepper=b'p' * 32)
    with open_runtime(other) as rt:
        with pytest.raises(Exception):
            rt.saver.get_tuple({'configurable': {'thread_id': 'T-enc'}})

def test_vault_roundtrip_ciphertext_and_tamper_detection(pg_url):
    st = settings(pg_url)
    with open_runtime(st, setup=True) as rt:
        a, b = rt.vault.put({'secret': 'alpha-1111'}), rt.vault.put({'secret': 'beta-2222'})
        assert rt.vault.get(a) == {'secret': 'alpha-1111'} and contains(pg_url, 'alpha-1111')['lawi_vault'] == 0
        with rt.pool.connection() as c:        # swap ciphertexts between refs: the ref is bound as associated data
            ra = c.execute('select nonce, tag, ciphertext from lawi_vault where ref=%s', (a,)).fetchone()
            c.execute('update lawi_vault set nonce=%s, tag=%s, ciphertext=%s where ref=%s', (ra['nonce'], ra['tag'], ra['ciphertext'], b))
        with pytest.raises(ValueError): rt.vault.get(b)
        rt.vault.delete(a)
        with pytest.raises(KeyError): rt.vault.get(a)

# ---------------------------------------------------------------- retention
def age_threads(url, thread_ids, days):
    old = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with psycopg.connect(url, autocommit=True) as c:
        c.execute("update checkpoints set checkpoint = jsonb_set(checkpoint, '{ts}', to_jsonb(%s::text)) where thread_id = any(%s)", (old, thread_ids))

def test_retention_dry_run_deletes_nothing_keeps_confirmed_and_ignores_recent(pg_url):
    st = settings(pg_url); sup, pay = SupplierMock(), PaymentSandbox()
    run_booking(st, 'T-confirmed', sup=sup, pay=pay)
    stage(st, 'T-open', sup, pay, lambda app, rt: run_intake(app, ANSWERS_A[:5]))
    stage(st, 'T-recent', sup, pay, lambda app, rt: run_intake(app, ANSWERS_A[:3]))
    age_threads(pg_url, ['T-confirmed', 'T-open'], 120)
    with open_runtime(st) as rt:
        assert {t for t, _ in stale_threads(rt.pool, 90)} == {'T-confirmed', 'T-open'}
        dry = {r['thread_id']: r['action'] for r in purge_threads(rt, 90)}
        assert dry == {'T-confirmed': 'keep_confirmed_booking', 'T-open': 'delete'}
        assert rt.saver.get_tuple({'configurable': {'thread_id': 'T-open'}}) is not None      # dry run changed nothing
        done = {r['thread_id']: r['action'] for r in purge_threads(rt, 90, apply=True)}
        assert done['T-open'] == 'deleted' and done['T-confirmed'] == 'keep_confirmed_booking'
        assert rt.saver.get_tuple({'configurable': {'thread_id': 'T-open'}}) is None
        assert rt.saver.get_tuple({'configurable': {'thread_id': 'T-confirmed'}}) is not None
        assert rt.saver.get_tuple({'configurable': {'thread_id': 'T-recent'}}) is not None
        purge_threads(rt, 90, apply=True, include_confirmed=True)
        assert rt.saver.get_tuple({'configurable': {'thread_id': 'T-confirmed'}}) is None

def test_prune_keeps_the_latest_state_and_the_conversation_still_works(pg_url):
    st, sup, pay = settings(pg_url), SupplierMock(), PaymentSandbox()
    stage(st, 'T-prune', sup, pay, lambda app, rt: run_intake(app, ANSWERS_A), setup=True)
    def count(rt):
        with rt.pool.connection() as c:
            return c.execute("select count(*) as n from checkpoints where thread_id='T-prune'").fetchone()['n']
    def prune_then_resume(app, rt):
        before = count(rt); prune_history(rt, ['T-prune']); after = count(rt)
        assert after < before and after >= 1
        assert app.pending()['type'] == 'designer_review'
        app.resume({'designer_approved': True}); return app.last_reply()
    assert 'Reply YES' in stage(st, 'T-prune', sup, pay, prune_then_resume)

# ---------------------------------------------------------------- least privilege
def test_app_role_can_run_the_service_but_cannot_change_the_schema(pg_url, pg_server):
    with psycopg.connect(pg_url, autocommit=True) as c:
        for r in ('lawi_mig_t', 'lawi_app_t'):
            c.execute(f'drop role if exists {r}'); c.execute(f'create role {r} login')
        c.execute('grant usage, create on schema public to lawi_mig_t; grant usage on schema public to lawi_app_t')
        c.execute('alter default privileges for role lawi_mig_t in schema public grant select, insert, update, delete on tables to lawi_app_t')
    as_role = lambda r: pg_url.replace('postgres:@', f'{r}:@', 1)
    mig, app = settings(as_role('lawi_mig_t')), settings(as_role('lawi_app_t'))
    pool = make_pool(mig); ensure_schema(pool, mig); pool.close()                          # the migrator creates the tables
    sup, pay = SupplierMock(), PaymentSandbox()
    stage(app, 'T-role', sup, pay, lambda a, rt: run_intake(a, ANSWERS_A))                  # the app role runs a conversation
    with open_runtime(app) as rt, rt.pool.connection() as c:
        with pytest.raises(psycopg.errors.InsufficientPrivilege): c.execute('create table should_fail (x int)')
        with pytest.raises(psycopg.errors.InsufficientPrivilege): c.execute('drop table checkpoints')

# ---------------------------------------------------------------- scripts
def run_script(name, url, *args, extra_env=None):
    env = {**os.environ, 'LAWI_DATABASE_URL': url, 'LAWI_ENV': 'development', 'LAWI_PG_POOL_MIN': '1', 'LAWI_PG_POOL_MAX': '4',
           'LAWI_CHECKPOINT_AES_KEY': __import__('base64').b64encode(CK).decode(), 'LAWI_VAULT_KEY': __import__('base64').b64encode(VK).decode(), **(extra_env or {})}
    return subprocess.run([sys.executable, f'scripts/{name}', *args], cwd=ROOT, env=env, capture_output=True, text=True)

def test_init_script_check_then_create_then_check(pg_url):
    assert run_script('init_db.py', pg_url, '--check').returncode == 1                       # nothing there yet
    r = run_script('init_db.py', pg_url); assert r.returncode == 0, r.stderr + r.stdout
    assert run_script('init_db.py', pg_url).returncode == 0                                  # idempotent
    assert run_script('init_db.py', pg_url, '--check').returncode == 0

def test_init_script_reports_bad_configuration(pg_url):
    r = run_script('init_db.py', pg_url, extra_env={'LAWI_CHECKPOINT_AES_KEY': 'nope'})
    assert r.returncode == 2 and 'Configuration error' in r.stdout

def test_purge_script_is_a_dry_run_by_default(pg_url):
    st = settings(pg_url); sup, pay = SupplierMock(), PaymentSandbox()
    stage(st, 'T-old', sup, pay, lambda app, rt: run_intake(app, ANSWERS_A[:4]), setup=True)
    age_threads(pg_url, ['T-old'], 200)
    r = run_script('purge_threads.py', pg_url, '--days', '90'); assert r.returncode == 0 and 'T-old' in r.stdout and 'Dry run' in r.stdout
    with open_runtime(st) as rt: assert rt.saver.get_tuple({'configurable': {'thread_id': 'T-old'}}) is not None
    r = run_script('purge_threads.py', pg_url, '--days', '90', '--apply'); assert 'deleted' in r.stdout
    with open_runtime(st) as rt: assert rt.saver.get_tuple({'configurable': {'thread_id': 'T-old'}}) is None

def test_gen_keys_prints_three_valid_keys():
    out = subprocess.run([sys.executable, 'scripts/gen_keys.py'], cwd=ROOT, capture_output=True, text=True).stdout.strip().splitlines()
    names = [l.split('=', 1)[0] for l in out]
    assert names == ['LAWI_CHECKPOINT_AES_KEY', 'LAWI_VAULT_KEY', 'LAWI_THREAD_PEPPER']
    assert all(len(__import__('base64').b64decode(l.split('=', 1)[1])) == 32 for l in out) and len({l.split('=', 1)[1] for l in out}) == 3
