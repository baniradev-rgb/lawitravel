"""The service on a real Postgres: state survives restarts, two server instances share one database
safely, and traveler details are encrypted at rest."""
import json, threading
import psycopg, pytest
from fastapi.testclient import TestClient

from lawi.persistence import open_runtime
from lawi.service.app import create_app
from lawi.service.runner import Conflict
from lawi.service.settings import ServiceSettings
from lawi.service.wiring import build_conversations
from lawi.service.whatsapp import RecordingClient, build_text_payload, sign_payload, Inbound
from lawi.notify import RecordingLeadSender, RecordingDesignerNotifier
from .test_persistence import settings as pg_settings, contains
from .test_referral import ops
from .test_service import travelers, MARKER
from .test_intake import ANSWERS_A

SECRET, ADMIN, FORM = 'app-secret', 'a' * 32, 'f' * 40
DIGITS, PHONE = '14155550100', '+14155550100'


def svc(mode='referral'):
    return ServiceSettings(mode=mode, dev=True, verify_token='v', app_secret=SECRET, admin_token=ADMIN, form_secret=FORM,
                           forms_base_url='https://site.test/forms', public_base_url='https://api.test')


class Proc:
    """One server 'process': its own pool, conversations and WhatsApp outbox. Leads stand for an external system."""
    def __init__(self, pgs, mode, leads, setup=False, external=None):
        self.cm = open_runtime(pgs, setup=setup); self.rt = self.cm.__enter__()
        self.wa, self.notifier, self.s = RecordingClient(), RecordingDesignerNotifier(), svc(mode)
        sup, pay = external or (None, None)          # supplier and payment gateway are EXTERNAL: they outlive our processes
        self.conv = build_conversations(self.s, rt=self.rt, wa=self.wa, designer_notifier=self.notifier, lead_sender=leads, operators=ops(),
                                        supplier=sup, payments=pay)
        self.client = TestClient(create_app(self.s, conversations=self.conv)); self.auth = {'Authorization': f'Bearer {ADMIN}'}

    def say(self, text, msg_id, digits=DIGITS):
        body = json.dumps(build_text_payload(digits, text, msg_id)).encode()
        return self.client.post('/webhooks/whatsapp', content=body, headers={'x-hub-signature-256': sign_payload(body, SECRET)})

    def close(self): self.cm.__exit__(None, None, None)
    @property
    def tid(self): return self.conv.thread_for(PHONE)


def test_referral_journey_survives_a_restart_at_every_step_with_encrypted_leads(pg_url):
    pgs, leads = pg_settings(pg_url), RecordingLeadSender()
    p = Proc(pgs, 'referral', leads, setup=True)
    for i, t in enumerate(['Hi'] + ANSWERS_A): p.say(t, f'w{i}')
    tid = p.tid; p.close()                                                        # --- process 1 stops at designer review
    p = Proc(pgs, 'referral', leads)
    q = p.client.get('/admin/queue', headers=p.auth).json()['items']
    assert [(i['kind'], i['thread_id']) for i in q] == [('designer_review', tid)]   # the human queue is in Postgres
    assert p.say('Hi', 'w0').status_code == 200 and p.wa.outbox == []               # a Meta retry after the restart is a duplicate
    assert p.client.post(f'/admin/threads/{tid}/decision', json={'designer_approved': True}, headers=p.auth).status_code == 200
    assert 'Indicative estimate' in p.wa.to(PHONE)[-1]['body']; p.close()           # --- process 2 approved
    p = Proc(pgs, 'referral', leads); p.say('Yes, connect me', 'w99')
    assert len(leads.sent) == 1 and 'licensed partner operator' in p.wa.to(PHONE)[-2]['body']
    item = p.client.get('/admin/leads', headers=p.auth).json()['items'][0]
    assert item['lead']['name'] == 'Sam Carter' and item['status'] == 'sent'         # decrypted on read
    p.close()
    with psycopg.connect(pg_url, autocommit=True) as c:
        raw = str(c.execute('select * from lawi_leads').fetchall()) + str(c.execute('select thread_id from checkpoints').fetchall())
    for secret in ('Sam Carter', 'sam@example.com', DIGITS):
        assert secret not in raw, secret                                            # no names, emails or numbers in readable columns
    for t in ('lawi_vault', 'checkpoint_writes', 'checkpoint_blobs'):
        assert contains(pg_url, 'Sam Carter')[t] == 0

def test_full_mode_form_and_payment_across_restarts_keep_documents_out_of_checkpoints(pg_url):
    from lawi.mock.supplier import SupplierMock
    from lawi.mock.payments import PaymentSandbox
    pgs, leads, ext = pg_settings(pg_url), RecordingLeadSender(), (SupplierMock(), PaymentSandbox())
    p = Proc(pgs, 'full', leads, setup=True, external=ext)
    for i, t in enumerate(['Hi'] + ANSWERS_A): p.say(t, f'w{i}')
    p.client.post(f'/admin/threads/{p.tid}/decision', json={'designer_approved': True}, headers=p.auth); p.say('yes', 'wy')
    token = next(m['body'] for m in p.wa.to(PHONE) if 'secure traveler form' in m['body']).rsplit('/t/', 1)[1]; p.close()
    p = Proc(pgs, 'full', leads, external=ext)                                       # new process: the form link still works
    assert p.client.post(f'/forms/traveler/{token}', json=travelers()).status_code == 200
    assert 'secure payment link' in p.wa.to(PHONE)[-1]['body']
    link_id = next(iter(ext[1].links)); payload, sig = ext[1].simulate_webhook(link_id, 'paid'); p.close()
    p = Proc(pgs, 'full', leads, external=ext)                                       # another new process: the payment link index survives
    r = p.client.post('/webhooks/payments', content=payload.encode(), headers={'x-signature': sig})
    assert r.status_code == 200 and r.json() == {'status': 'processed'}
    bid = p.conv._app(p.tid).state['booking']['id']
    assert p.rt.store.get(bid)['status'] == 'confirmed' and any('confirmed' in m['body'] for m in p.wa.to(PHONE))
    assert p.client.post('/webhooks/payments', content=payload.encode(), headers={'x-signature': sig}).json() == {'status': 'already_processed'}
    p.close()
    hits = contains(pg_url, MARKER)
    assert hits['checkpoint_writes'] == hits['checkpoint_blobs'] == hits['checkpoints'] == hits['lawi_bookings'] == hits['lawi_vault'] == 0


def test_two_server_instances_share_one_database_without_double_processing(pg_url):
    pgs, leads = pg_settings(pg_url), RecordingLeadSender()
    a = Proc(pgs, 'referral', leads, setup=True); b = Proc(pgs, 'referral', leads)
    m = Inbound('wamid.shared', PHONE, 'text', 'Hi', {}, 1); results = []
    ts = [threading.Thread(target=lambda c=c: results.append(c.handle_inbound(m))) for c in (a.conv, b.conv) * 3]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert results.count('processed') == 1 and results.count('duplicate') == 5
    assert len(a.wa.outbox) + len(b.wa.outbox) == 1
    a.close(); b.close()

def test_a_double_clicked_approval_from_two_instances_applies_once(pg_url):
    pgs, leads = pg_settings(pg_url), RecordingLeadSender()
    a = Proc(pgs, 'referral', leads, setup=True); b = Proc(pgs, 'referral', leads)
    for i, t in enumerate(['Hi'] + ANSWERS_A): a.say(t, f'w{i}')
    outcomes = []
    def decide(c):
        try: outcomes.append(c.conv.designer_decide(a.tid, {'designer_approved': True, 'notes': '', 'senior_approved': False})['status'])
        except Conflict: outcomes.append('conflict')
    ts = [threading.Thread(target=decide, args=(c,)) for c in (a, b)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert sorted(outcomes) == ['conflict', 'ok']
    estimates = [m for p in (a, b) for m in p.wa.to(PHONE) if 'Indicative estimate' in m['body']]
    assert len(estimates) == 1
    a.close(); b.close()

def test_readiness_reports_a_missing_schema(pg_url):
    pgs = pg_settings(pg_url)
    with open_runtime(pgs, setup=False) as rt:
        s = svc(); conv = build_conversations(s, rt=rt, wa=RecordingClient(), operators=ops())
        client = TestClient(create_app(s, conversations=conv))
        assert client.get('/readyz').status_code == 503
    with open_runtime(pgs, setup=True) as rt:
        conv = build_conversations(svc(), rt=rt, wa=RecordingClient(), operators=ops())
        assert TestClient(create_app(svc(), conversations=conv)).get('/readyz').status_code == 200


def test_handoff_consent_resolve_and_stop_on_real_postgres(pg_url):
    from lawi.notify import RecordingLeadSender
    p = Proc(pg_settings(pg_url), 'referral', RecordingLeadSender(), setup=True)
    try:
        p.say('Hi', 'w1'); p.say('I want to book now, please send an official quote', 'w2')
        db = p.conv.deps.db; assert db.kind == 'postgres' and len(db.list_handoffs('Pending')) == 1 and db.list_leads() == []
        p.say('YES', 'w3'); assert db.list_leads()[0]['consent'] == 'Y'
        body = {'quote': {'currency': 'usd', 'valid_until': '2099-01-01', 'lines': [{'description': 'Lodge', 'amount': 1000}]}}
        r = p.client.post(f'/api/admin/handoffs/{p.tid}/resolve', json=body, headers=p.auth).json()
        assert r['delivered'] and any(m['kind'] == 'document' for m in p.wa.outbox) and db.list_handoffs('Resolved')
        p.say('STOP', 'w4'); assert db.list_leads() == [] and db.list_handoffs() == []
        assert p.client.get('/api/health').json()['database'] == 'ok'
    finally:
        p.close()


def test_saved_quotes_send_and_audit_on_real_postgres(pg_url):
    from lawi.notify import RecordingLeadSender
    from .test_designer_quotes import SPEC
    p = Proc(pg_settings(pg_url), 'referral', RecordingLeadSender(), setup=True)
    try:
        p.say('Hi', 'q1'); p.say('I want to book now, please send an official quote', 'q2'); p.say('YES', 'q3')
        r = p.client.post('/api/admin/quotes', json={'thread_id': p.tid, 'quote': SPEC}, headers=p.auth).json()
        assert r['totals']['total'] == 4370 and r['status'] == 'draft'
        with psycopg.connect(pg_url) as c:                       # the quote itself is encrypted at rest
            raw = str(c.execute('select * from lawi_vault').fetchall()) + str(c.execute('select * from lawi_quotes').fetchall())
        assert 'Sarah' not in raw and 'Mara Serena' not in raw
        s = p.client.post(f"/api/admin/quotes/{r['id']}/send", json={'format': 'image'}, headers=p.auth).json()
        assert s['delivered'] and s['quote']['sent_via'] == ['image']
        assert p.client.post(f"/api/admin/handoffs/{p.tid}/resolve", json={'quote_id': r['id']}, headers=p.auth).json()['status'] == 'resolved'
        acts = [a['action'] for a in p.client.get('/api/admin/audit', params={'thread_id': p.tid}, headers=p.auth).json()['items']]
        assert acts == ['handoff_resolved', 'quote_sent', 'quote_saved']
        assert p.client.get(f"/api/admin/quotes/{r['id']}/pdf", headers=p.auth).content[:5] == b'%PDF-'
    finally:
        p.close()
