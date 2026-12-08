"""Production persistence: PostgresSaver (LangGraph checkpoints), the Postgres booking store,
the encrypted traveler vault, privacy-preserving thread ids, schema setup and retention.

Environment variables
  LAWI_DATABASE_URL         postgresql://user:pass@host:5432/dbname?sslmode=require
  LAWI_PG_POOL_MIN / _MAX   pool size (defaults 2 / 10)
  LAWI_CHECKPOINT_AES_KEY   base64, 16/24/32 bytes: encrypts graph state at rest
  LAWI_VAULT_KEY            base64, 16/24/32 bytes: encrypts traveler documents (use a DIFFERENT key)
  LAWI_THREAD_PEPPER        base64 secret for hashing phone numbers into thread ids
  LAWI_ENV                  'production' makes missing keys a hard error
Generate keys with:  python scripts/gen_keys.py
"""
import base64, contextlib, hashlib, hmac, os, time
from dataclasses import dataclass, field
from typing import Optional

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.serde.encrypted import EncryptedSerializer

from .booking import BookingWorkflow
from .booking_store import PgBookingStore, PgEncryptedVault

SCHEMA_LOCK_ID = 727001          # advisory lock so concurrent deploys do not race on migrations
DEV_PEPPER = b'dev-only-pepper-do-not-use-in-production'


class ConfigError(RuntimeError):
    pass


def _key_from_env(name, required):
    raw = os.getenv(name)
    if not raw:
        if required: raise ConfigError(f'{name} is required in production')
        return None
    try:
        key = base64.b64decode(raw, validate=True)
    except Exception as e:
        raise ConfigError(f'{name} must be base64: {e}')
    if len(key) not in (16, 24, 32):
        raise ConfigError(f'{name} must decode to 16, 24 or 32 bytes (got {len(key)})')
    return key


@dataclass
class PgSettings:
    url: str
    pool_min: int = 2
    pool_max: int = 10
    checkpoint_key: Optional[bytes] = None
    vault_key: Optional[bytes] = None
    thread_pepper: bytes = DEV_PEPPER
    production: bool = False

    @classmethod
    def from_env(cls):
        url = os.getenv('LAWI_DATABASE_URL')
        if not url:
            raise ConfigError('LAWI_DATABASE_URL is not set')
        prod = os.getenv('LAWI_ENV', 'development').lower() == 'production'
        pepper = _key_from_env('LAWI_THREAD_PEPPER', prod)
        s = cls(url=url, pool_min=int(os.getenv('LAWI_PG_POOL_MIN', 2)), pool_max=int(os.getenv('LAWI_PG_POOL_MAX', 10)),
                checkpoint_key=_key_from_env('LAWI_CHECKPOINT_AES_KEY', prod),
                vault_key=_key_from_env('LAWI_VAULT_KEY', prod),
                thread_pepper=pepper or DEV_PEPPER, production=prod)
        s.validate()
        return s

    def validate(self):
        if self.pool_min < 1 or self.pool_max < self.pool_min:
            raise ConfigError('invalid pool sizes')
        if self.production:
            if 'sslmode=' not in self.url:
                raise ConfigError("production LAWI_DATABASE_URL must set sslmode (for example sslmode=require or verify-full)")
            if self.thread_pepper == DEV_PEPPER:
                raise ConfigError('production requires LAWI_THREAD_PEPPER')
            if self.checkpoint_key and self.vault_key and self.checkpoint_key == self.vault_key:
                raise ConfigError('use different keys for LAWI_CHECKPOINT_AES_KEY and LAWI_VAULT_KEY')


# ------------------------------------------------------------------ thread ids
def thread_id_for(phone: str, case: int = 1, pepper: bytes = DEV_PEPPER) -> str:
    """Stable id for one traveler's trip, without a raw phone number in database keys.
    Increase `case` when the same traveler starts a new trip after the previous one closed."""
    mac = hmac.new(pepper, f'{phone}|{case}'.encode(), hashlib.sha256).hexdigest()
    return f'wa-{mac[:32]}'


# ------------------------------------------------------------------ pool, saver, schema
def make_pool(settings: PgSettings) -> ConnectionPool:
    """Pool configured the way PostgresSaver requires: autocommit, dict rows, no prepared
    statements (safe behind PgBouncer). check= validates connections after a DB restart."""
    return ConnectionPool(
        conninfo=settings.url, min_size=settings.pool_min, max_size=settings.pool_max,
        kwargs={'autocommit': True, 'prepare_threshold': 0, 'row_factory': dict_row},
        check=ConnectionPool.check_connection, open=True, name='lawi')


def build_saver(pool: ConnectionPool, settings: PgSettings) -> PostgresSaver:
    serde = EncryptedSerializer.from_pycryptodome_aes(key=settings.checkpoint_key) if settings.checkpoint_key else None
    return PostgresSaver(pool, serde=serde)


def _acquire_schema_lock(conn, timeout_s: float = 120.0):
    """Take the migration lock by POLLING pg_try_advisory_lock, never by blocking in
    pg_advisory_lock. Why: LangGraph's migrations run CREATE INDEX CONCURRENTLY, which waits
    for every other running statement to finish. A deploy blocked inside pg_advisory_lock IS a
    running statement, so the lock holder and the waiters would deadlock each other forever."""
    deadline = time.monotonic() + timeout_s
    while True:
        if conn.execute('select pg_try_advisory_lock(%s) as got', (SCHEMA_LOCK_ID,)).fetchone()['got']:
            return
        if time.monotonic() > deadline:
            raise TimeoutError('could not acquire the schema migration lock (another deploy is running?)')
        time.sleep(0.2)


def ensure_schema(pool: ConnectionPool, settings: PgSettings):
    """Create or migrate every table. Run at deploy time (scripts/init_db.py), not per request.
    Idempotent, and serialised across processes with an advisory lock."""
    with pool.connection() as lock_conn:
        _acquire_schema_lock(lock_conn)
        try:
            build_saver(pool, settings).setup()
            PgBookingStore(pool).create_schema()
            if settings.vault_key:
                PgEncryptedVault(pool, settings.vault_key).create_schema()
            from .service.store import PgServiceStore
            PgServiceStore(pool, None).create_schema()
            from .db_helpers import PgDb
            PgDb(pool).create_schema()
        finally:
            lock_conn.execute('select pg_advisory_unlock(%s)', (SCHEMA_LOCK_ID,))


def schema_status(pool: ConnectionPool) -> dict:
    with pool.connection() as c:
        tables = {r['table_name'] for r in c.execute(
            "select table_name from information_schema.tables where table_schema = 'public'").fetchall()}
        ver = c.execute('select max(v) as v from checkpoint_migrations').fetchone()['v'] if 'checkpoint_migrations' in tables else None
    want = {'checkpoints', 'checkpoint_blobs', 'checkpoint_writes', 'checkpoint_migrations', 'lawi_bookings',
            'lawi_inbox', 'lawi_queue', 'lawi_index', 'lawi_leads', 'lawi_quotes', 'lawi_audit', 'destinations', 'hotels_and_lodges',
            'experiences', 'visa_and_entry', 'seasonal_tips', 'faq', 'leads_register', 'handoffs_log', 'airport_transfers',
            'airlines', 'car_rentals'}
    return {'ok': want <= tables, 'missing': sorted(want - tables), 'checkpoint_migration_version': ver,
            'vault_table': 'lawi_vault' in tables}


# ------------------------------------------------------------------ runtime wiring
@dataclass
class Runtime:
    settings: PgSettings
    pool: ConnectionPool
    saver: PostgresSaver
    store: PgBookingStore
    vault: PgEncryptedVault = None


@contextlib.contextmanager
def open_runtime(settings: PgSettings = None, setup: bool = False):
    """One pool + saver per process. Use as a context manager at application startup, e.g. in a
    FastAPI lifespan. setup=True is for tests and local runs only."""
    settings = settings or PgSettings.from_env()
    pool = make_pool(settings)
    try:
        pool.wait(timeout=15)
        if setup:
            ensure_schema(pool, settings)
        vault = PgEncryptedVault(pool, settings.vault_key) if settings.vault_key else None
        yield Runtime(settings, pool, build_saver(pool, settings), PgBookingStore(pool), vault)
    finally:
        pool.close()


def make_deps(rt: Runtime, supplier=None, payments=None, **kw):
    """Deps whose booking workflow persists to Postgres. supplier and payments stand for the
    EXTERNAL systems (they keep their own state across our restarts). mode defaults to
    LAWI_MODE, then 'referral'."""
    from .graph import Deps
    from .mock.supplier import SupplierMock
    from .mock.payments import PaymentSandbox
    supplier = supplier or SupplierMock(); payments = payments or PaymentSandbox()
    mode = kw.pop('mode', None) or os.getenv('LAWI_MODE', 'referral')
    if rt.vault is None:
        raise ConfigError('LAWI_VAULT_KEY is required to run against Postgres')
    wf = BookingWorkflow(supplier, payments, store=rt.store, vault=rt.vault, enabled=(mode == 'full'))
    return Deps(supplier=supplier, payments=payments, workflow=wf, mode=mode, **kw)


def make_app(rt: Runtime, thread_id: str, supplier=None, payments=None, **deps_kw):
    from .graph import LawiApp
    return LawiApp(make_deps(rt, supplier, payments, **deps_kw), thread_id=thread_id, checkpointer=rt.saver)


# ------------------------------------------------------------------ retention
def stale_threads(pool: ConnectionPool, days: int):
    """Threads whose newest checkpoint is older than `days`."""
    with pool.connection() as c:
        rows = c.execute(
            """select thread_id, max((checkpoint->>'ts')::timestamptz) as last_ts
               from checkpoints group by thread_id
               having max((checkpoint->>'ts')::timestamptz) < now() - make_interval(days => %s)
               order by last_ts""", (days,)).fetchall()
    return [(r['thread_id'], r['last_ts']) for r in rows]


def thread_summary(saver: PostgresSaver, thread_id: str) -> dict:
    tup = saver.get_tuple({'configurable': {'thread_id': thread_id}})
    vals = (tup.checkpoint.get('channel_values') if tup else None) or {}
    booking = vals.get('booking') or {}
    return {'booking_status': booking.get('status'), 'confirmed': booking.get('status') == 'confirmed',
            'flags': vals.get('flags') or []}


def purge_threads(rt: Runtime, days: int, apply: bool = False, include_confirmed: bool = False):
    """Delete stale conversation state. Dry run by default. Threads with a CONFIRMED booking are
    kept unless include_confirmed=True (financial and legal retention is a separate decision).
    Returns a list of dicts describing what was (or would be) done."""
    report = []
    for tid, last in stale_threads(rt.pool, days):
        info = thread_summary(rt.saver, tid)
        action = 'keep_confirmed_booking' if (info['confirmed'] and not include_confirmed) else 'delete'
        if apply and action == 'delete':
            rt.saver.delete_thread(tid)
            action = 'deleted'
        report.append({'thread_id': tid, 'last_activity': last, 'booking_status': info['booking_status'], 'action': action})
    return report


def prune_history(rt: Runtime, thread_ids):
    """Keep only the latest checkpoint per thread (drops step-by-step history, keeps the state).
    Good for finished trips you must retain but do not need to replay."""
    thread_ids = list(thread_ids)
    if thread_ids:
        rt.saver.prune(thread_ids, strategy='keep_latest')
    return len(thread_ids)
