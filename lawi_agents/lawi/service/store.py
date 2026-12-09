"""Service state beyond the graph: webhook dedupe, the human work queue, one-time claims/index,
and referral leads. Memory backend for tests and local runs, Postgres backend for production.
Lead details (name, phone) are encrypted with the vault key before they reach the database."""
import threading, time
from contextlib import contextmanager
from datetime import datetime, timezone

MAX_WAITING = 20


def _now():
    return datetime.now(timezone.utc).isoformat()


class MemoryServiceStore:
    def __init__(self):
        self._lock = threading.RLock()
        self.seen, self.queue, self.index, self.leads, self._tlocks = {}, {}, {}, {}, {}

    def mark_seen(self, msg_id):
        with self._lock:
            if msg_id in self.seen: return False
            self.seen[msg_id] = time.time(); return True

    def release_seen(self, msg_id):
        with self._lock: self.seen.pop(msg_id, None)

    def queue_open(self, thread_id, kind, summary):
        """Returns True when this opens a NEW item (or changes its kind): the caller alerts designers once."""
        with self._lock:
            cur = self.queue.get(thread_id); created = cur is None or cur['kind'] != kind
            self.queue[thread_id] = {'thread_id': thread_id, 'kind': kind, 'summary': dict(summary),
                                     'created_at': _now() if created else cur['created_at'], 'updated_at': _now()}
            if not created: self.queue[thread_id]['summary'].setdefault('waiting_messages', cur['summary'].get('waiting_messages', []))
            return created

    def queue_add_waiting(self, thread_id, text):
        with self._lock:
            item = self.queue.get(thread_id)
            if item:
                w = item['summary'].setdefault('waiting_messages', []); w.append(text); del w[:-MAX_WAITING]

    def queue_close(self, thread_id):
        with self._lock: self.queue.pop(thread_id, None)

    def queue_get(self, thread_id):
        with self._lock: return dict(self.queue[thread_id]) if thread_id in self.queue else None

    def queue_list(self):
        with self._lock: return sorted((dict(v) for v in self.queue.values()), key=lambda x: x['created_at'])

    def claim(self, kind, ref, thread_id=''):
        with self._lock:
            if (kind, ref) in self.index: return False
            self.index[(kind, ref)] = thread_id; return True

    def release(self, kind, ref):
        with self._lock: self.index.pop((kind, ref), None)

    def lookup(self, kind, ref):
        with self._lock: return self.index.get((kind, ref))

    def lead_save(self, lead_id, thread_id, operator_id, lead, status):
        with self._lock:
            cur = self.leads.get(lead_id)
            self.leads[lead_id] = {'lead_id': lead_id, 'thread_id': thread_id, 'operator_id': operator_id,
                                   'lead': lead, 'status': status, 'created_at': cur['created_at'] if cur else _now(), 'updated_at': _now()}

    def lead_get(self, lead_id):
        with self._lock: return dict(self.leads[lead_id]) if lead_id in self.leads else None

    def lead_list(self, status=None):
        with self._lock: return [dict(v) for v in self.leads.values() if status in (None, v['status'])]

    def lead_set_status(self, lead_id, status):
        with self._lock: self.leads[lead_id]['status'] = status; self.leads[lead_id]['updated_at'] = _now()

    def purge_inbox(self, days):
        with self._lock:
            cutoff = time.time() - days * 86400
            old = [k for k, v in self.seen.items() if v < cutoff]
            for k in old: del self.seen[k]
            return len(old)

    @contextmanager
    def lock(self, name):
        with self._lock: lk = self._tlocks.setdefault(name, threading.RLock())
        with lk: yield


SERVICE_DDL = [
    "create table if not exists lawi_inbox (msg_id text primary key, seen_at timestamptz not null default now())",
    "create index if not exists lawi_inbox_seen_idx on lawi_inbox (seen_at)",
    """create table if not exists lawi_queue (
        thread_id text primary key, kind text not null, summary jsonb not null default '{}'::jsonb,
        created_at timestamptz not null default now(), updated_at timestamptz not null default now())""",
    """create table if not exists lawi_index (
        kind text not null, ref text not null, thread_id text not null default '',
        created_at timestamptz not null default now(), primary key (kind, ref))""",
    """create table if not exists lawi_leads (
        lead_id text primary key, thread_id text not null, operator_id text not null, lead_ref text not null,
        status text not null, created_at timestamptz not null default now(), updated_at timestamptz not null default now())""",
]


class PgServiceStore:
    """Needs a pool opened with autocommit=True and dict_row (persistence.make_pool) and the vault."""
    def __init__(self, pool, vault):
        self.pool, self.vault = pool, vault

    def create_schema(self):
        with self.pool.connection() as c:
            for stmt in SERVICE_DDL: c.execute(stmt)

    def _q(self, sql, params=()):
        with self.pool.connection() as c:
            cur = c.execute(sql, params)
            return cur.fetchall() if cur.description else cur.rowcount

    def mark_seen(self, msg_id):
        return self._q('insert into lawi_inbox (msg_id) values (%s) on conflict do nothing', (msg_id,)) == 1

    def release_seen(self, msg_id):
        self._q('delete from lawi_inbox where msg_id = %s', (msg_id,))

    def queue_open(self, thread_id, kind, summary):
        from psycopg.types.json import Jsonb
        rows = self._q('select kind, summary from lawi_queue where thread_id = %s', (thread_id,))
        created = not rows or rows[0]['kind'] != kind
        if not created:
            summary = {**summary, 'waiting_messages': rows[0]['summary'].get('waiting_messages', [])}
        self._q("""insert into lawi_queue (thread_id, kind, summary) values (%s, %s, %s)
                   on conflict (thread_id) do update set kind = excluded.kind, summary = excluded.summary,
                   updated_at = now(), created_at = case when lawi_queue.kind <> excluded.kind then now() else lawi_queue.created_at end""",
                (thread_id, kind, Jsonb(summary)))
        return created

    def queue_add_waiting(self, thread_id, text):
        from psycopg.types.json import Jsonb
        rows = self._q('select summary from lawi_queue where thread_id = %s', (thread_id,))
        if rows:
            s = rows[0]['summary']; w = s.setdefault('waiting_messages', []); w.append(text); del w[:-MAX_WAITING]
            self._q('update lawi_queue set summary = %s, updated_at = now() where thread_id = %s', (Jsonb(s), thread_id))

    def queue_close(self, thread_id):
        self._q('delete from lawi_queue where thread_id = %s', (thread_id,))

    @staticmethod
    def _item(r):
        return {'thread_id': r['thread_id'], 'kind': r['kind'], 'summary': r['summary'],
                'created_at': r['created_at'].isoformat(), 'updated_at': r['updated_at'].isoformat()}

    def queue_get(self, thread_id):
        rows = self._q('select * from lawi_queue where thread_id = %s', (thread_id,))
        return self._item(rows[0]) if rows else None

    def queue_list(self):
        return [self._item(r) for r in self._q('select * from lawi_queue order by created_at')]

    def claim(self, kind, ref, thread_id=''):
        return self._q('insert into lawi_index (kind, ref, thread_id) values (%s, %s, %s) on conflict do nothing', (kind, ref, thread_id)) == 1

    def release(self, kind, ref):
        self._q('delete from lawi_index where kind = %s and ref = %s', (kind, ref))

    def lookup(self, kind, ref):
        rows = self._q('select thread_id from lawi_index where kind = %s and ref = %s', (kind, ref))
        return rows[0]['thread_id'] if rows else None

    def lead_save(self, lead_id, thread_id, operator_id, lead, status):
        rows = self._q('select lead_ref from lawi_leads where lead_id = %s', (lead_id,))
        if rows:
            self._q('update lawi_leads set status = %s, updated_at = now() where lead_id = %s', (status, lead_id))
        else:
            ref = self.vault.put(lead)                       # encrypted before it reaches the table
            self._q('insert into lawi_leads (lead_id, thread_id, operator_id, lead_ref, status) values (%s, %s, %s, %s, %s)',
                    (lead_id, thread_id, operator_id, ref, status))

    def _lead(self, r):
        return {'lead_id': r['lead_id'], 'thread_id': r['thread_id'], 'operator_id': r['operator_id'], 'status': r['status'],
                'lead': self.vault.get(r['lead_ref']), 'created_at': r['created_at'].isoformat(), 'updated_at': r['updated_at'].isoformat()}

    def lead_get(self, lead_id):
        rows = self._q('select * from lawi_leads where lead_id = %s', (lead_id,))
        return self._lead(rows[0]) if rows else None

    def lead_list(self, status=None):
        rows = self._q('select * from lawi_leads order by created_at') if status is None else \
               self._q('select * from lawi_leads where status = %s order by created_at', (status,))
        return [self._lead(r) for r in rows]

    def lead_set_status(self, lead_id, status):
        self._q('update lawi_leads set status = %s, updated_at = now() where lead_id = %s', (status, lead_id))

    def purge_inbox(self, days):
        return self._q("delete from lawi_inbox where seen_at < now() - make_interval(days => %s)", (days,))

    @contextmanager
    def lock(self, name):
        with self.pool.connection() as c:
            c.execute('select pg_advisory_lock(hashtext(%s))', ('svc:' + name,))
            try: yield
            finally: c.execute('select pg_advisory_unlock(hashtext(%s))', ('svc:' + name,))
