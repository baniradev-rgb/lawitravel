"""Persistence for the booking workflow: records + idempotency keys, and an encrypted
vault for traveler documents. The LangGraph checkpointer stores graph state; THIS stores
what must survive a restart for money-moving steps to stay safe (never double-book,
never lose a payment link, never keep passport data in the checkpoint tables).

Two backends with one interface:
  Memory*  : tests and local development
  Pg*      : production (Postgres)"""
import json, threading, uuid
from contextlib import contextmanager


# ------------------------------------------------------------------ in-memory backends
class MemoryBookingStore:
    def __init__(self):
        self.data, self._keys, self._locks = {}, {}, {}
        self._guard = threading.Lock()

    def get(self, bid):
        return self.data.get(bid)

    def put(self, rec):
        self.data[rec['id']] = rec
        self._keys[rec['key']] = rec['id']

    def by_key(self, key):
        return self._keys.get(key)

    @contextmanager
    def lock(self, name):
        with self._guard:
            lk = self._locks.setdefault(name, threading.RLock())
        with lk:
            yield


class MemoryVault:
    def __init__(self):
        self.data = {}

    def put(self, data: dict) -> str:
        ref = 'vault-' + uuid.uuid4().hex
        self.data[ref] = data
        return ref

    def get(self, ref):
        return self.data[ref]

    def delete(self, ref):
        self.data.pop(ref, None)


# ------------------------------------------------------------------ Postgres backends
# One statement per entry: the pool runs with prepare_threshold=0 (required by PostgresSaver),
# and Postgres rejects prepared statements that contain more than one command.
BOOKINGS_DDL = [
    """create table if not exists lawi_bookings (
        id          text primary key,
        idem_key    text not null unique,
        quote_id    text not null,
        status      text not null,
        record      jsonb not null,
        updated_at  timestamptz not null default now()
    )""",
    "create index if not exists lawi_bookings_status_idx on lawi_bookings (status)",
]

VAULT_DDL = [
    """create table if not exists lawi_vault (
        ref         text primary key,
        nonce       bytea not null,
        tag         bytea not null,
        ciphertext  bytea not null,
        created_at  timestamptz not null default now()
    )""",
    "create index if not exists lawi_vault_created_idx on lawi_vault (created_at)",
]


class PgBookingStore:
    """Booking records in Postgres. Needs a psycopg_pool ConnectionPool opened with
    autocommit=True and row_factory=dict_row (persistence.make_pool does this)."""
    def __init__(self, pool):
        self.pool = pool

    def create_schema(self):
        with self.pool.connection() as c:
            for stmt in BOOKINGS_DDL:
                c.execute(stmt)

    def get(self, bid):
        with self.pool.connection() as c:
            row = c.execute('select record from lawi_bookings where id = %s', (bid,)).fetchone()
        return row['record'] if row else None

    def put(self, rec):
        from psycopg.types.json import Jsonb
        with self.pool.connection() as c:
            c.execute(
                """insert into lawi_bookings (id, idem_key, quote_id, status, record, updated_at)
                   values (%s, %s, %s, %s, %s, now())
                   on conflict (id) do update
                   set status = excluded.status, record = excluded.record, updated_at = now()""",
                (rec['id'], rec['key'], rec['quote_id'], rec['status'], Jsonb(rec)))

    def by_key(self, key):
        with self.pool.connection() as c:
            row = c.execute('select id from lawi_bookings where idem_key = %s', (key,)).fetchone()
        return row['id'] if row else None

    @contextmanager
    def lock(self, name):
        """Cross-process lock per booking (a payment webhook and a graph resume can race).
        Holds one pool connection while locked, so keep pool max_size above the number of
        concurrent bookings being processed."""
        with self.pool.connection() as c:
            c.execute('select pg_advisory_lock(hashtext(%s))', (name,))
            try:
                yield
            finally:
                c.execute('select pg_advisory_unlock(hashtext(%s))', (name,))


class PgEncryptedVault:
    """Traveler documents (names, passport details) encrypted with AES-GCM before they
    touch the database. The ref is bound to the ciphertext as associated data. Graph state
    and checkpoints only ever hold the ref."""
    def __init__(self, pool, key: bytes):
        if len(key) not in (16, 24, 32):
            raise ValueError('vault key must be 16, 24 or 32 bytes')
        self.pool, self.key = pool, key

    def create_schema(self):
        with self.pool.connection() as c:
            for stmt in VAULT_DDL:
                c.execute(stmt)

    def put(self, data: dict) -> str:
        from Crypto.Cipher import AES
        ref = 'vault-' + uuid.uuid4().hex
        cipher = AES.new(self.key, AES.MODE_GCM)
        cipher.update(ref.encode())
        ct, tag = cipher.encrypt_and_digest(json.dumps(data).encode())
        with self.pool.connection() as c:
            c.execute('insert into lawi_vault (ref, nonce, tag, ciphertext) values (%s, %s, %s, %s)',
                      (ref, cipher.nonce, tag, ct))
        return ref

    def get(self, ref):
        from Crypto.Cipher import AES
        with self.pool.connection() as c:
            row = c.execute('select nonce, tag, ciphertext from lawi_vault where ref = %s', (ref,)).fetchone()
        if not row:
            raise KeyError(ref)
        cipher = AES.new(self.key, AES.MODE_GCM, nonce=bytes(row['nonce']))
        cipher.update(ref.encode())
        return json.loads(cipher.decrypt_and_verify(bytes(row['ciphertext']), bytes(row['tag'])))

    def delete(self, ref):
        with self.pool.connection() as c:
            c.execute('delete from lawi_vault where ref = %s', (ref,))

    def purge_older_than(self, days: int) -> int:
        with self.pool.connection() as c:
            cur = c.execute("delete from lawi_vault where created_at < now() - make_interval(days => %s)", (days,))
            return cur.rowcount
