"""The HTTP service, exercised through real HTTP requests (FastAPI TestClient) with signed webhooks."""
import json, logging, threading
import pytest
from fastapi.testclient import TestClient

from lawi.service.app import create_app
from lawi.service.settings import ServiceSettings, ServiceConfigError
from lawi.service.wiring import build_conversations
from lawi.service.whatsapp import RecordingClient, build_text_payload, sign_payload, parse_webhook, Inbound
from lawi.service.forms import make_token
from lawi.service import cli
from lawi.notify import RecordingLeadSender, RecordingDesignerNotifier
from .test_referral import ops
from .test_intake import ANSWERS_A

SECRET, ADMIN, FORM = 'app-secret', 'a' * 32, 'f' * 40
DIGITS, PHONE = '14155550100', '+14155550100'
MARKER = 'ZX7654321'


class Harness:
    def __init__(self, mode='referral', lead_sender=None, **kw):
        self.settings = ServiceSettings(mode=mode, dev=True, verify_token='vtok', app_secret=SECRET, admin_token=ADMIN, form_secret=FORM,
                                        forms_base_url='https://site.test/forms', public_base_url='https://api.test',
                                        cors_origins=['https://www.lawitravel.com'], **kw)
        self.wa, self.notifier, self.leads = RecordingClient(), RecordingDesignerNotifier(), lead_sender or RecordingLeadSender()
        self.conv = build_conversations(self.settings, wa=self.wa, designer_notifier=self.notifier, lead_sender=self.leads, operators=ops())
        self.app = create_app(self.settings, conversations=self.conv)
        self.client = TestClient(self.app)
        self.n = 0

    def say(self, text, digits=DIGITS, msg_id=None, **kw):
        self.n += 1
        body = json.dumps(build_text_payload(digits, text, msg_id or f'wamid.{self.n:05d}', **kw)).encode()
        return self.client.post('/webhooks/whatsapp', content=body, headers={'x-hub-signature-256': sign_payload(body, SECRET), 'content-type': 'application/json'})

    def drive(self, answers=ANSWERS_A, digits=DIGITS):
        assert self.say('Hi', digits).status_code == 200
        for a in answers: assert self.say(a, digits).status_code == 200

    def last(self, to=PHONE): return self.wa.to(to)[-1]['body']
    def auth(self): return {'Authorization': f'Bearer {ADMIN}'}
    def tid(self, phone=PHONE): return self.conv.thread_for(phone)
    def approve(self, notes='ok'):
        return self.client.post(f'/admin/threads/{self.tid()}/decision', json={'designer_approved': True, 'notes': notes}, headers=self.auth())


# ---------------------------------------------------------------- webhook security
def test_verification_handshake_accepts_only_the_right_token():
    h = Harness()
    ok = h.client.get('/webhooks/whatsapp', params={'hub.mode': 'subscribe', 'hub.verify_token': 'vtok', 'hub.challenge': '12345'})
    assert ok.status_code == 200 and ok.text == '12345'
    assert h.client.get('/webhooks/whatsapp', params={'hub.mode': 'subscribe', 'hub.verify_token': 'wrong', 'hub.challenge': '1'}).status_code == 403
    assert h.client.get('/webhooks/whatsapp').status_code == 403

def test_bad_missing_or_wrong_secret_signatures_are_rejected_and_nothing_runs():
    h = Harness(); body = json.dumps(build_text_payload(DIGITS, 'Hi', 'wamid.x')).encode()
    for headers in ({}, {'x-hub-signature-256': 'sha256=deadbeef'}, {'x-hub-signature-256': sign_payload(body, 'other-secret')}):
        assert h.client.post('/webhooks/whatsapp', content=body, headers=headers).status_code == 403
    assert h.wa.outbox == [] and h.conv._app(h.tid()).state == {}

def test_malformed_body_is_a_400_and_oversize_is_a_413():
    h = Harness(); raw = b'not json'
    assert h.client.post('/webhooks/whatsapp', content=raw, headers={'x-hub-signature-256': sign_payload(raw, SECRET)}).status_code == 400
    big = b'x' * 1_100_000
    assert h.client.post('/webhooks/whatsapp', content=big, headers={'x-hub-signature-256': sign_payload(big, SECRET)}).status_code == 413

# ---------------------------------------------------------------- inbound handling
def test_first_message_gets_ai_disclosure_and_buttons_sent_to_the_sender():
    h = Harness(); h.say('Hi')
    first = h.wa.to(PHONE)[0]
    assert 'AI' in first['body'] and 'save your answers' in first['body'] and first['options'] == ['Yes, continue', 'Not now']

def test_duplicate_meta_retries_are_processed_once():
    h = Harness(); h.say('Hi', msg_id='wamid.same'); n = len(h.wa.outbox)
    h.say('Hi', msg_id='wamid.same'); h.say('Hi', msg_id='wamid.same')
    assert len(h.wa.outbox) == n

def test_simultaneous_duplicate_deliveries_run_exactly_once():
    h = Harness(); results = []
    m = Inbound('wamid.race', PHONE, 'text', 'Hi', {}, 1)
    ts = [threading.Thread(target=lambda: results.append(h.conv.handle_inbound(m))) for _ in range(8)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert results.count('processed') == 1 and results.count('duplicate') == 7 and len(h.wa.outbox) == 1

def test_voice_notes_and_images_get_a_polite_reply_without_touching_the_graph():
    h = Harness()
    h.say('', kind='audio'); h.say('', kind='image')
    bodies = [m['body'] for m in h.wa.to(PHONE)]
    assert "can't listen to voice notes" in bodies[0] and "can't view images" in bodies[1]
    assert h.conv._app(h.tid()).state == {}

def test_interactive_button_replies_are_read_as_text():
    payload = {'entry': [{'changes': [{'value': {'messages': [{'from': DIGITS, 'id': 'w1', 'timestamp': '5', 'type': 'interactive',
               'interactive': {'type': 'button_reply', 'button_reply': {'id': 'opt0', 'title': 'Yes, continue'}}}]}}]}]}
    m = parse_webhook(payload)[0]; assert m.kind == 'text' and m.text == 'Yes, continue' and m.sender == PHONE
    h = Harness(); h.say('Hi')
    body = json.dumps(dict(payload, entry=[{'changes': [{'value': {'messages': [dict(payload['entry'][0]['changes'][0]['value']['messages'][0], id='w2')]}}]}])).encode()
    h.client.post('/webhooks/whatsapp', content=body, headers={'x-hub-signature-256': sign_payload(body, SECRET)})
    assert 'language' in h.last().lower()

def test_status_receipts_without_messages_are_ignored():
    h = Harness(); body = json.dumps({'entry': [{'changes': [{'value': {'statuses': [{'id': 'x', 'status': 'delivered'}]}}]}]}).encode()
    r = h.client.post('/webhooks/whatsapp', content=body, headers={'x-hub-signature-256': sign_payload(body, SECRET)})
    assert r.status_code == 200 and r.json() == {'received': 0} and h.wa.outbox == []

def test_market_comes_from_the_ad_then_the_phone_prefix_then_the_default():
    h = Harness(ad_markets={'AD-DIASPORA': 'B'})
    h.say('Hi', digits='447700900123', referral={'source_id': 'AD-DIASPORA'})
    h.say('Hi', digits='254712345678'); h.say('Hi', digits='14155550100')
    market = lambda p: h.conv._app(h.conv.thread_for(p)).state['market']
    assert market('+447700900123') == 'B' and market('+254712345678') == 'C' and market('+14155550100') == 'A'

# ---------------------------------------------------------------- the referral journey over HTTP
def test_whole_referral_journey_over_http():
    h = Harness(); h.drive()
    q = h.client.get('/admin/queue', headers=h.auth()).json()['items']
    assert [(i['kind'], i['thread_id']) for i in q] == [('designer_review', h.tid())]
    assert len(h.notifier.alerts) == 1 and 'Sam' not in str(h.notifier.alerts) and PHONE not in str(h.notifier.alerts)   # alerts carry no traveler details
    detail = h.client.get(f'/admin/threads/{h.tid()}', headers=h.auth()).json()
    assert detail['pending']['type'] == 'designer_review' and detail['pending']['mode'] == 'referral'
    assert detail['pending']['estimate']['low'] < detail['pending']['estimate']['high'] and detail['pending']['operator_preview']
    assert detail['pending']['itinerary']['days'][0]['day'] == 1 and any(m['role'] == 'human' for m in detail['recent_messages'])
    r = h.approve(); assert r.status_code == 200 and r.json()['next'] is None
    msg = h.wa.to(PHONE)[-1]
    assert 'Indicative estimate' in msg['body'] and 'estimate only' in msg['body'] and msg['options'] == ['Yes, connect me', 'Change something']
    assert h.leads.sent == [] and h.client.get('/admin/queue', headers=h.auth()).json()['items'] == []
    h.say('Yes, connect me')
    assert len(h.leads.sent) == 1 and 'licensed partner operator' in [m['body'] for m in h.wa.to(PHONE)][-2]
    lead = h.client.get('/admin/leads', headers=h.auth()).json()['items'][0]
    assert lead['status'] == 'sent' and lead['lead']['name'] == 'Sam Carter' and 'insulin' not in str(lead)

def test_messages_while_a_designer_reviews_are_held_for_the_designer_not_fed_to_the_graph():
    h = Harness(); h.drive(); before = h.conv._app(h.tid()).state['trip_brief'].copy()
    h.say('Can you also add a beach? my card is 4111 1111 1111 1111')
    assert 'designer is still reviewing' in h.last()
    item = h.client.get('/admin/queue', headers=h.auth()).json()['items'][0]
    waiting = item['summary']['waiting_messages']
    assert len(waiting) == 1 and 'beach' in waiting[0] and '4111' not in waiting[0]
    assert h.conv._app(h.tid()).state['trip_brief'] == before and len(h.notifier.alerts) == 1      # no second alert

def test_handoff_flow_human_replies_and_resolves():
    h = Harness(); h.say('Hi'); h.say('Yes'); h.say('English'); h.say('This is a scam and I want a refund')
    q = h.client.get('/admin/queue', headers=h.auth()).json()['items']; assert q[0]['kind'] == 'handoff'
    h.say('hello??'); assert 'A person from our team has your conversation' in h.last()
    r = h.client.post(f'/admin/threads/{h.tid()}/reply', json={'text': 'Hi, this is Amara. I am sorry about this.'}, headers=h.auth())
    assert r.json() == {'delivered': True} and h.last() == 'Hi, this is Amara. I am sorry about this.'
    assert h.client.post(f'/admin/threads/{h.tid()}/resolve', json={'resolved': True}, headers=h.auth()).status_code == 200

def test_decisions_need_a_pending_review_and_valid_input():
    h = Harness(); h.say('Hi')
    assert h.client.post(f'/admin/threads/{h.tid()}/decision', json={'designer_approved': True}, headers=h.auth()).status_code == 409
    assert h.client.post(f'/admin/threads/{h.tid()}/decision', json={'approved': True}, headers=h.auth()).status_code == 422
    assert h.client.get('/admin/threads/unknown', headers=h.auth()).status_code == 404

def test_lead_delivery_failure_is_queued_and_retryable():
    sender = RecordingLeadSender(fail=True); h = Harness(lead_sender=sender)
    h.drive(); h.approve(); h.say('yes')
    leads = h.client.get('/admin/leads', headers=h.auth()).json()['items']
    assert leads[0]['status'] == 'failed' and h.client.get('/admin/queue', headers=h.auth()).json()['items'][0]['kind'] == 'handoff'
    sender.fail = False
    r = h.client.post(f"/admin/leads/{leads[0]['lead_id']}/retry", headers=h.auth()); assert r.json() == {'status': 'sent'}
    assert len(sender.sent) == 1 and h.client.post('/admin/leads/L-nope/retry', headers=h.auth()).status_code == 404

# ---------------------------------------------------------------- opt-out, limits, failures
def test_stop_opts_out_and_later_messages_are_ignored():
    h = Harness(); h.say('Hi'); n = len(h.wa.outbox); h.say('STOP')
    assert 'stopped messaging you' in h.last() and h.client.get('/admin/queue', headers=h.auth()).json()['items'][0]['kind'] == 'opt_out'
    n = len(h.wa.outbox); h.say('hello again'); assert len(h.wa.outbox) == n

def test_rate_limit_warns_once_then_drops():
    h = Harness(rate_limit_per_min=3)
    for t in ['Hi', 'Yes', 'English', 'a', 'b', 'c', 'd']: h.say(t)
    bodies = [m['body'] for m in h.wa.to(PHONE)]
    assert sum('very quickly' in b for b in bodies) == 1 and len(bodies) == 4          # 3 replies + one warning

def test_closed_window_uses_the_template_or_queues_a_delivery_failure():
    h = Harness(reopen_template='plan_ready'); h.drive(); h.wa.window_closed = True
    assert h.approve().status_code == 200
    assert h.wa.to(PHONE)[-1] == {'to': PHONE, 'kind': 'template', 'body': 'plan_ready', 'options': []}
    items = h.client.get('/admin/queue', headers=h.auth()).json()['items']
    assert any(i['kind'] == 'delivery_failed' for i in items) and any(a['kind'] == 'delivery_failed' for a in h.notifier.alerts)
    h2 = Harness(); h2.drive(); h2.wa.window_closed = True; h2.approve()
    assert not any(m['kind'] == 'template' for m in h2.wa.outbox)

def test_a_crash_while_processing_apologises_alerts_and_logs_no_message_text(monkeypatch, caplog):
    h = Harness(); h.say('Hi')
    import lawi.graph as g
    monkeypatch.setattr(g.LawiApp, 'say', lambda self, text, **kw: (_ for _ in ()).throw(RuntimeError('boom ' + text)))
    with caplog.at_level(logging.INFO):
        r = h.say('Yes top-secret-text')
    assert r.status_code == 200 and 'Sorry, something went wrong' in h.last()
    assert any(i['kind'] == 'processing_error' for i in h.client.get('/admin/queue', headers=h.auth()).json()['items'])
    assert 'top-secret-text' not in caplog.text and PHONE not in caplog.text and 'boom' not in caplog.text

def test_logs_never_contain_traveler_text_names_or_numbers(caplog):
    h = Harness()
    with caplog.at_level(logging.DEBUG):
        h.drive(); h.approve(); h.say('yes')
    for secret in ('Sam Carter', 'sam@example.com', PHONE, DIGITS, 'anniversary'):
        assert secret not in caplog.text, secret

# ---------------------------------------------------------------- admin auth, headers, CORS, health
def test_admin_requires_the_bearer_token():
    h = Harness()
    for headers in ({}, {'Authorization': 'Bearer wrong'}, {'Authorization': ADMIN}, {'Authorization': 'Basic ' + ADMIN}):
        assert h.client.get('/admin/queue', headers=headers).status_code == 401
    assert h.client.get('/admin/queue', headers=h.auth()).status_code == 200
    off = Harness(); off.settings.admin_token = ''
    assert off.client.get('/admin/queue', headers=off.auth()).status_code == 503

def test_security_headers_and_cors():
    h = Harness(); r = h.client.get('/healthz')
    assert r.json() == {'status': 'ok', 'mode': 'referral'} and r.headers['x-content-type-options'] == 'nosniff' and r.headers['cache-control'] == 'no-store'
    ok = h.client.options('/forms/traveler/x', headers={'Origin': 'https://www.lawitravel.com', 'Access-Control-Request-Method': 'POST'})
    bad = h.client.options('/forms/traveler/x', headers={'Origin': 'https://evil.example', 'Access-Control-Request-Method': 'POST'})
    assert ok.headers.get('access-control-allow-origin') == 'https://www.lawitravel.com' and 'access-control-allow-origin' not in bad.headers

def test_readiness_and_dev_outbox():
    h = Harness(); assert h.client.get('/readyz').json() == {'status': 'ready'}
    h.say('Hi'); assert len(h.client.get('/dev/outbox', params={'to': PHONE}).json()['items']) == 1

def test_dev_endpoints_do_not_exist_outside_dev():
    s = ServiceSettings(dev=False, verify_token='v', app_secret=SECRET, admin_token=ADMIN)
    app = create_app(s, conversations=build_conversations(ServiceSettings(dev=True), operators=ops()))
    assert TestClient(app).get('/dev/outbox').status_code == 404

# ---------------------------------------------------------------- full mode: secure form and payments
def full_to_form(h):
    h.drive(); h.approve(); h.say('yes')
    link = next(m['body'] for m in h.wa.to(PHONE) if 'secure traveler form' in m['body'])
    return link.rsplit('/t/', 1)[1]

def travelers(n=2):
    return {'travelers': [{'full_name': f'Pat Traveler{i}', 'nationality': 'US', 'passport_expiry': '2030-01-01', 'passport_number': MARKER} for i in range(n)]}

def test_referral_mode_has_no_payment_or_form_endpoints():
    h = Harness()
    assert h.client.post('/webhooks/payments', content=b'{}').status_code == 404
    assert h.client.get('/forms/traveler/x').status_code == 404 and h.client.post('/forms/traveler/x', json=travelers()).status_code == 404

def test_full_mode_form_link_is_sent_and_documents_go_to_the_vault_only():
    h = Harness(mode='full'); token = full_to_form(h)
    assert h.client.get(f'/forms/traveler/{token}').json() == {'travelers_expected': 2, 'already_submitted': False}
    r = h.client.post(f'/forms/traveler/{token}', json=travelers()); assert r.status_code == 200 and r.json() == {'ok': True}
    assert 'secure payment link' in h.last()
    assert MARKER not in str(h.conv._app(h.tid()).state) and MARKER in str(h.conv.deps.workflow.vault.data)
    assert h.client.post(f'/forms/traveler/{token}', json=travelers()).status_code == 409           # a link works once

def test_form_errors_never_echo_input_and_allow_a_corrected_resubmission():
    h = Harness(mode='full'); token = full_to_form(h)
    bad = travelers(); bad['travelers'][0]['full_name'] = 'x'
    r = h.client.post(f'/forms/traveler/{token}', json=bad)
    assert r.status_code == 422 and MARKER not in r.text and 'Pat' not in r.text
    r = h.client.post(f'/forms/traveler/{token}', json=travelers(1))                                # wrong count: booking-level validation
    assert r.status_code == 422 and 'expected 2 travelers' in r.text and MARKER not in r.text
    assert h.client.post(f'/forms/traveler/{token}', json=travelers(2)).status_code == 200          # the same link still works

def test_form_tokens_must_be_genuine_unexpired_and_for_this_service():
    h = Harness(mode='full'); token = full_to_form(h)
    assert h.client.get('/forms/traveler/' + token[:-3] + 'abc').status_code == 400
    assert h.client.get('/forms/traveler/garbage').status_code == 400
    expired = make_token(FORM, h.tid(), 'B-x', ttl_s=-10); assert h.client.get('/forms/traveler/' + expired).status_code == 400
    forged = make_token('another-secret-another-secret-123', h.tid(), 'B-x'); assert h.client.post('/forms/traveler/' + forged, json=travelers()).status_code == 400
    assert h.client.post(f'/forms/traveler/{token}', content=b'x' * 70_000).status_code == 413

def test_full_mode_payment_webhook_confirms_once_and_rejects_forgeries():
    h = Harness(mode='full'); token = full_to_form(h); h.client.post(f'/forms/traveler/{token}', json=travelers())
    link = next(iter(h.conv.deps.payments.links)); payload, sig = h.conv.deps.payments.simulate_webhook(link, 'paid')
    assert h.client.post('/webhooks/payments', content=payload.encode(), headers={'x-signature': 'forged'}).status_code == 401
    assert h.client.post('/webhooks/payments', content=json.dumps({'link_id': 'PL-nope'}).encode(),
                         headers={'x-signature': h.conv.deps.payments.sign(json.dumps({'link_id': 'PL-nope'}))}).status_code == 404
    r = h.client.post('/webhooks/payments', content=payload.encode(), headers={'x-signature': sig})
    assert r.json() == {'status': 'processed'} and any('confirmed' in m['body'] for m in h.wa.to(PHONE))
    vouchers = len(h.conv._app(h.tid()).state['booking']['vouchers'])
    assert h.client.post('/webhooks/payments', content=payload.encode(), headers={'x-signature': sig}).json() == {'status': 'already_processed'}
    assert len(h.conv._app(h.tid()).state['booking']['vouchers']) == vouchers

# ---------------------------------------------------------------- settings, CLI
def test_production_settings_are_strict():
    base = dict(env='production', verify_token='v', app_secret='s', wa_token='t', wa_phone_number_id='1', admin_token='a' * 24,
                public_base_url='https://api.example.com', lead_webhook_url='https://hooks.example.com/x')
    ServiceSettings(**base).validate()
    for patch, msg in (({'dev': True}, 'LAWI_DEV'), ({'admin_token': 'short'}, 'LAWI_ADMIN_TOKEN'), ({'public_base_url': 'http://x'}, 'https'),
                       ({'lead_webhook_url': ''}, 'LAWI_LEAD_WEBHOOK_URL'), ({'app_secret': ''}, 'WHATSAPP_APP_SECRET'), ({'mode': 'nope'}, 'LAWI_MODE'),
                       ({'mode': 'full'}, 'LAWI_FORM_SECRET')):
        with pytest.raises(ServiceConfigError, match=msg): ServiceSettings(**{**base, **patch}).validate()

def test_production_refuses_sample_operators_and_in_memory_state():
    s = ServiceSettings(env='production', verify_token='v', app_secret='s', wa_token='t', wa_phone_number_id='1', admin_token='a' * 24,
                        public_base_url='https://api.example.com', lead_webhook_url='https://h.example.com/x')
    from lawi.operators import default_registry, RegistryError
    with pytest.raises(RegistryError, match='sample operator'): build_conversations(s, operators=default_registry())
    with pytest.raises(RuntimeError, match='requires Postgres'): build_conversations(s, operators=ops())

def test_review_cli_drives_the_queue_end_to_end():
    h = Harness(); h.drive(); out = []
    c = TestClient(h.app, headers=h.auth())
    assert cli.run(['queue'], c, out.append) == 0 and 'designer_review' in out[0] and '1 item(s)' in out[-1]
    assert cli.run(['show', h.tid()], c, out.append) == 0
    assert cli.run(['approve', h.tid(), 'looks', 'good'], c, out.append) == 0 and 'approved' in out[-1]
    h.say('yes'); assert cli.run(['leads'], c, out.append) == 0 and '1 lead(s)' in out[-1]
    assert cli.run(['approve', h.tid()], c, out.append) == 1 and 'error 409' in out[-1]
    assert cli.run([], c, out.append) == 2 and cli.run(['reply', h.tid(), 'Hello there'], c, out.append) == 0
    bad = TestClient(h.app, headers={'Authorization': 'Bearer nope'}); assert cli.run(['queue'], bad, out.append) == 1
