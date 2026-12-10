"""db_helpers: the knowledge base (11 tables from sql/kb_schema.sql), the consent-gated leads register and the
handoffs log. Two backends with one interface: MemoryDb (tests, local runs) and PgDb (production).

Rules enforced here, not in the callers:
  * save_lead() refuses to write anything unless consent is True (GDPR, NDPR, Kenya DPA: explicit YES first).
  * forget() deletes a person's rows from leads_register and handoffs_log (the STOP command).
  * Handoff summaries are redacted of card/passport numbers before they are written.
  * KB reads use a whitelist of tables, columns and filters: no caller-supplied SQL fragments, ever."""
import os
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from .security import redact_pii

SCHEMA_PATH = Path(__file__).resolve().parent.parent / 'sql' / 'kb_schema.sql'

KB_STATUSES_DEFAULT = ('verified',)
ALL_STATUSES = ('verified', 'needs_review', 'needs_approval', 'retired')


def kb_statuses_from_env(env=None):
    """Which row statuses the bot may quote: LAWI_KB_STATUSES, comma separated, default 'verified'.
    Unknown words are ignored; an empty or invalid value falls back to the safe default."""
    raw = (env if env is not None else os.getenv('LAWI_KB_STATUSES', '')) or ''
    got = tuple(dict.fromkeys(x.strip().lower() for x in raw.split(',') if x.strip().lower() in ALL_STATUSES))
    return got or KB_STATUSES_DEFAULT


KB_TABLES = {
    # name: (equality filters, case-insensitive contains filters {param: column}, max filters {param: column}, text-search columns, order by)
    'destinations': (['country', 'type'], {}, {}, ['name', 'highlights', 'notes'], 'country, name'),
    'hotels_and_lodges': (['country', 'area', 'budget_tier', 'type', 'segment', 'partner'], {'style': 'style'}, {'max_price': 'price_from_usd_pp'},
                          ['name', 'best_for', 'area'], 'country, price_from_usd_pp nulls last, name'),
    'experiences': (['country', 'area', 'category', 'difficulty'], {}, {'max_price': 'price_from_usd_pp'},
                    ['name', 'includes', 'area'], 'country, name'),
    'airport_transfers': (['country', 'city', 'airport_code', 'transfer_type', 'vehicle_type'], {'area': 'destination_area'},
                          {'max_price': 'price_one_way_usd'}, ['city', 'destination_area', 'airport_name', 'supplier'], 'country, price_one_way_usd nulls last'),
    'airlines': (['iata_code', 'carrier_type', 'country_base'], {}, {}, ['airline_name', 'primary_hubs', 'key_routes'], 'airline_name'),
    'car_rentals': (['country', 'fleet_category', 'driver_type'], {}, {'max_price': 'daily_rate_usd'},
                    ['provider_name', 'vehicle_model', 'city_hubs'], 'country, daily_rate_usd nulls last'),
    'visa_and_entry': (['country'], {'topic': 'topic'}, {}, ['topic', 'notes', 'applies_to'], 'country, topic'),
    'seasonal_tips': (['country'], {'month': 'month'}, {}, ['weather', 'wildlife_highlight', 'insider_tips'], 'country, id'),
    'faq': (['category'], {}, {}, ['question', 'approved_answer'], 'id'),
}
ALL_TABLES = list(KB_TABLES) + ['leads_register', 'handoffs_log']


class ConsentError(Exception):
    pass


def _clean(row):
    out = {}
    for k, v in row.items():
        if isinstance(v, Decimal): v = float(v)
        elif isinstance(v, (datetime, date)): v = v.isoformat()
        out[k] = v
    return out


def _now():
    return datetime.now(timezone.utc)


class _Base:
    statuses = KB_STATUSES_DEFAULT

    def _set_statuses(self, statuses):
        self.statuses = tuple(statuses) if statuses else kb_statuses_from_env()

    def _check_table(self, table):
        if table not in KB_TABLES: raise ValueError(f'unknown knowledge base table: {table}')
        return KB_TABLES[table]

    @staticmethod
    def _handoff_summary(summary):
        clean, _ = redact_pii(summary or '')
        return clean[:1000]

    def thread_handoffs(self, thread_for, status=None):
        """Handoffs with a thread id derived from the WhatsApp number (no raw number needed by callers)."""
        out = []
        for h in self.list_handoffs(status):
            h = dict(h); h['thread_id'] = thread_for(h['whatsapp']); out.append(h)
        return out


class MemoryDb(_Base):
    kind = 'memory'

    def __init__(self, statuses=None):
        self._set_statuses(statuses)
        self.tables = {t: [] for t in ALL_TABLES}
        self._seq = {t: 0 for t in ALL_TABLES}

    def create_schema(self): pass

    def health(self): return {'ok': True, 'backend': 'memory'}

    def _insert(self, table, row):
        self._seq[table] += 1
        row = dict(row); row.setdefault('id', self._seq[table]); self.tables[table].append(row); return row

    def kb_insert(self, table, row):
        self._check_table(table); return self._insert(table, row)["id"]

    def kb_list(self, table, filters=None, q=None, limit=25):
        eq, like, mx, search, _ = self._check_table(table)
        f, rows = filters or {}, []
        for r in self.tables[table]:
            if str(r.get('status') or 'verified').lower() not in self.statuses: continue       # rows without a status (tests, old data) count as verified
            if any(f.get(c) is not None and str(r.get(c) or '').lower() != str(f[c]).lower() for c in eq): continue
            if any(f.get(p) is not None and str(f[p]).lower() not in str(r.get(c) or '').lower() for p, c in like.items()): continue
            if any(f.get(p) is not None and (r.get(c) is None or float(r[c]) > float(f[p])) for p, c in mx.items()): continue
            if q and not any(q.lower() in str(r.get(c) or '').lower() for c in search): continue
            rows.append(_clean(r))
        return rows[:limit]

    def save_lead(self, lead, consent):
        if consent is not True: raise ConsentError('a lead is stored only after an explicit YES')
        row = {k: lead.get(k) for k in ('name', 'whatsapp', 'email', 'travel_dates', 'group_size', 'budget', 'interests', 'origin_country', 'notes')}
        row.update(consent='Y', consent_timestamp=_now(), timestamp=_now(), status='Pending', assigned_to=None)
        return self._insert('leads_register', row)['id']

    def list_leads(self, limit=100): return [_clean(r) for r in self.tables['leads_register']][:limit]

    def log_handoff(self, whatsapp, reason, summary):
        return self._insert('handoffs_log', dict(whatsapp=whatsapp, reason=reason, summary=self._handoff_summary(summary), status='Pending',
                                                 owner=None, timestamp=_now(), resolved_at=None))['id']

    def list_handoffs(self, status=None):
        return [_clean(r) for r in self.tables['handoffs_log'] if status in (None, r['status'])]

    def set_handoff(self, handoff_id, status, owner=None):
        for r in self.tables['handoffs_log']:
            if r['id'] == handoff_id:
                r['status'] = status; r['owner'] = owner or r['owner']
                if status == 'Resolved': r['resolved_at'] = _now()
                return True
        return False

    def forget(self, whatsapp):
        n = 0
        for t in ('leads_register', 'handoffs_log'):
            keep = [r for r in self.tables[t] if r.get('whatsapp') != whatsapp]
            n += len(self.tables[t]) - len(keep); self.tables[t] = keep
        return n


class PgDb(_Base):
    kind = 'postgres'

    def __init__(self, pool, statuses=None):
        self.pool = pool
        self._set_statuses(statuses)

    def _q(self, sql, params=()):
        with self.pool.connection() as c:
            cur = c.execute(sql, params)
            return cur.fetchall() if cur.description else cur.rowcount

    def create_schema(self):
        """Run by the migrator role (scripts/init_db.py). Idempotent: every statement is IF NOT EXISTS."""
        text = SCHEMA_PATH.read_text()
        text = re.sub(r'--[^\n]*', '', text)
        with self.pool.connection() as c:
            for stmt in [s.strip() for s in text.split(';') if s.strip()]:
                c.execute(stmt)

    def health(self):
        try:
            self._q('select 1'); return {'ok': True, 'backend': 'postgres'}
        except Exception:
            return {'ok': False, 'backend': 'postgres'}

    def kb_insert(self, table, row):
        self._check_table(table)
        row = {'status': 'verified', **row}       # same as MemoryDb: code that inserts without a status means verified (the xlsx loader always sets one)
        cols = [c for c in row if re.fullmatch(r'[a-z_]+', c)]
        sql = f"insert into {table} ({', '.join(cols)}) values ({', '.join(['%s'] * len(cols))}) returning id"
        return self._q(sql, [row[c] for c in cols])[0]['id']

    def kb_list(self, table, filters=None, q=None, limit=25):
        eq, like, mx, search, order = self._check_table(table)
        f, where, args = filters or {}, ['status = any(%s)'], [list(self.statuses)]       # the bot quotes only the allowed statuses
        for c in eq:
            if f.get(c) is not None: where.append(f'lower({c}::text) = lower(%s)'); args.append(str(f[c]))
        for p, c in like.items():
            if f.get(p) is not None: where.append(f'{c}::text ilike %s'); args.append(f'%{f[p]}%')
        for p, c in mx.items():
            if f.get(p) is not None: where.append(f'({c} is not null and {c} <= %s)'); args.append(f[p])
        if q:
            where.append('(' + ' or '.join(f'{c} ilike %s' for c in search) + ')'); args += [f'%{q}%'] * len(search)
        sql = f"select * from {table}" + (' where ' + ' and '.join(where) if where else '') + f' order by {order} limit %s'
        return [_clean(r) for r in self._q(sql, args + [min(int(limit), 100)])]

    def save_lead(self, lead, consent):
        if consent is not True: raise ConsentError('a lead is stored only after an explicit YES')
        cols = ('name', 'whatsapp', 'email', 'travel_dates', 'group_size', 'budget', 'interests', 'origin_country', 'notes')
        return self._q(f"insert into leads_register ({', '.join(cols)}, consent, consent_timestamp) values "
                       f"({', '.join(['%s'] * len(cols))}, 'Y', now()) returning id", [lead.get(c) for c in cols])[0]['id']

    def list_leads(self, limit=100):
        return [_clean(r) for r in self._q('select * from leads_register order by id desc limit %s', (limit,))]

    def log_handoff(self, whatsapp, reason, summary):
        return self._q('insert into handoffs_log (whatsapp, reason, summary) values (%s, %s, %s) returning id',
                       (whatsapp, reason, self._handoff_summary(summary)))[0]['id']

    def list_handoffs(self, status=None):
        if status: rows = self._q('select * from handoffs_log where status = %s order by id desc limit 200', (status,))
        else: rows = self._q('select * from handoffs_log order by id desc limit 200')
        return [_clean(r) for r in rows]

    def set_handoff(self, handoff_id, status, owner=None):
        return self._q("update handoffs_log set status = %s, owner = coalesce(%s, owner), "
                       "resolved_at = case when %s = 'Resolved' then now() else resolved_at end where id = %s",
                       (status, owner, status, handoff_id)) > 0

    def forget(self, whatsapp):
        return self._q('delete from leads_register where whatsapp = %s', (whatsapp,)) + \
               self._q('delete from handoffs_log where whatsapp = %s', (whatsapp,))
