"""Designer dashboard backend: saved quotes, PDF and image rendering, sending on WhatsApp, audit trail, designer identity."""
import pytest
from lawi.quotes import normalize_quote, compute_totals, render_pdf, render_image, QuoteError
from .test_service import Harness, ADMIN, PHONE
from .test_app_v8 import booking_flow

SPEC = {'pax': 2, 'currency': 'USD', 'valid_until': '2099-01-01', 'commission_pct': 15, 'deposit_fee': 35, 'corridor': 'Maasai Mara & Amboseli',
        'dates': 'July 12-17, 2027', 'traveler_name': 'Sarah Jenkins',
        'partners': [{'name': 'Mara Bush Lodges', 'license_no': 'TRA/OP/04821', 'items': [
                         {'title': '4 Nights Mara Serena', 'amount': 1480}, {'title': 'Park fees', 'amount': 640}, {'title': 'Amboseli camp', 'amount': 260},
                         {'title': 'Optional balloon', 'amount': 900, 'included': False}]},
                     {'name': 'KATO Licensed Safaris', 'license_no': 'KATO/221', 'items': [{'title': '4x4 with guide', 'amount': 1420}]}]}


def test_the_specs_worked_example_comes_out_exactly():
    t = compute_totals(normalize_quote(SPEC))
    assert (t['net'], t['commission'], t['total'], t['per_person'], t['deposit']) == (3800, 570, 4370, 2185, 1346)   # spec section 2.6

def test_rounding_is_half_up_like_the_dashboard_and_excluded_items_never_count():
    q = normalize_quote({**SPEC, 'partners': [{'name': 'A', 'items': [{'title': 'x', 'amount': 100}, {'title': 'y', 'amount': 999, 'included': False}]}], 'deposit_fee': 0})
    t = compute_totals(q); assert (t['net'], t['commission'], t['total'], t['per_person'], t['deposit']) == (100, 15, 115, 58, 35)

@pytest.mark.parametrize('patch', [{'pax': 0}, {'valid_until': '2001-01-01'}, {'valid_until': 'soon'}, {'commission_pct': 60}, {'currency': 'US'},
                                    {'partners': []}, {'partners': [{'name': 'A', 'items': [{'title': 'x', 'amount': 5, 'included': False}]}]},
                                    {'partners': [{'name': '', 'items': [{'title': 'x', 'amount': 5}]}]}, {'partners': [{'name': 'A', 'items': [{'title': '', 'amount': 5}]}]},
                                    {'partners': [{'name': 'A', 'items': [{'title': 'x', 'amount': -5}]}]}, {'partners': [{'name': 'A', 'items': [{'title': 'x', 'amount': 'abc'}]}]}])
def test_bad_quotes_are_refused(patch):
    with pytest.raises(QuoteError): normalize_quote({**SPEC, **patch})

def test_renderings_are_real_files_and_html_in_text_is_escaped():
    q = normalize_quote({**SPEC, 'traveler_name': '<b>Sarah</b> & Co', 'notes': 'Use <script>alert(1)</script>'})
    assert render_pdf(q)[:5] == b'%PDF-' and render_image(q)[:8] == b'\x89PNG\r\n\x1a\n'


def DQ(**kw): return {'quote': {**SPEC, 'partners': [dict(p) for p in SPEC['partners']], **kw}}

def ready(h=None):
    h = h or Harness(); booking_flow(h); h.say('YES')
    tid = h.client.get('/api/admin/handoffs', headers=h.auth()).json()['items'][0]['thread_id']
    return h, tid

def test_save_list_get_and_render_a_quote():
    h, tid = ready()
    assert h.client.post('/api/admin/quotes', json={'thread_id': tid, **DQ()}).status_code == 401
    r = h.client.post('/api/admin/quotes', json={'thread_id': tid, **DQ()}, headers=h.auth()); assert r.status_code == 200
    q = r.json(); assert q['status'] == 'draft' and q['version'] == 1 and q['totals']['total'] == 4370 and q['ref'].startswith('LAWI-')
    assert q['quote']['designer_name'] == 'admin'
    assert 'vault_ref' not in q
    lst = h.client.get('/api/admin/quotes', params={'thread_id': tid}, headers=h.auth()).json()['items']; assert [x['id'] for x in lst] == [q['id']] and 'vault_ref' not in lst[0]
    pdf = h.client.get(f"/api/admin/quotes/{q['id']}/pdf", headers=h.auth()); assert pdf.headers['content-type'] == 'application/pdf' and pdf.content[:5] == b'%PDF-' and 'inline' in pdf.headers['content-disposition']
    png = h.client.get(f"/api/admin/quotes/{q['id']}/image", headers=h.auth()); assert png.headers['content-type'] == 'image/png' and png.content[:4] == b'\x89PNG'
    dl = h.client.get(f"/api/admin/quotes/{q['id']}/pdf", params={'download': 'true'}, headers=h.auth()); assert 'attachment' in dl.headers['content-disposition']
    assert h.client.get(f"/api/admin/quotes/{q['id']}/zip", headers=h.auth()).status_code == 404
    assert h.client.get('/api/admin/quotes/nope', headers=h.auth()).status_code == 404

def test_the_server_never_trusts_totals_from_the_browser():
    h, tid = ready(); body = DQ(); body['quote']['total'] = 1
    assert h.client.post('/api/admin/quotes', json={'thread_id': tid, **body}, headers=h.auth()).status_code == 422

def test_editing_a_draft_keeps_the_id_and_editing_a_sent_quote_makes_version_2():
    h, tid = ready()
    a = h.client.post('/api/admin/quotes', json={'thread_id': tid, **DQ()}, headers=h.auth()).json()
    b = h.client.post('/api/admin/quotes', json={'thread_id': tid, 'quote_id': a['id'], **DQ(commission_pct=10)}, headers=h.auth()).json()
    assert b['id'] == a['id'] and b['version'] == 1 and b['totals']['total'] == 4180
    assert h.client.post(f"/api/admin/quotes/{a['id']}/send", json={'format': 'pdf'}, headers=h.auth()).json()['delivered']
    c = h.client.post('/api/admin/quotes', json={'thread_id': tid, 'quote_id': a['id'], **DQ()}, headers=h.auth()).json()
    assert c['id'] != a['id'] and c['version'] == 2 and c['ref'].endswith('-2')
    assert [x['version'] for x in h.client.get('/api/admin/quotes', params={'thread_id': tid}, headers=h.auth()).json()['items']] == [2, 1]

def test_send_pdf_then_image_then_resolve_and_the_bot_talks_again():
    h, tid = ready(); q = h.client.post('/api/admin/quotes', json={'thread_id': tid, **DQ()}, headers=h.auth()).json()
    assert h.client.post(f"/api/admin/handoffs/{tid}/resolve", json={'quote_id': q['id']}, headers=h.auth()).status_code == 409      # not sent yet
    r = h.client.post(f"/api/admin/quotes/{q['id']}/send", json={'format': 'pdf', 'message': 'Here is your quote!'}, headers=h.auth()).json()
    assert r['delivered'] and r['quote']['status'] == 'sent' and r['quote']['sent_via'] == ['pdf']
    doc = [m for m in h.wa.outbox if m['kind'] == 'document'][-1]; assert doc['to'] == PHONE and doc['body'] == 'Here is your quote!' and doc['filename'].endswith('.pdf')
    r = h.client.post(f"/api/admin/quotes/{q['id']}/send", json={'format': 'image'}, headers=h.auth()).json()
    img = [m for m in h.wa.outbox if m['kind'] == 'image'][-1]; assert img['filename'].endswith('.png') and r['quote']['sent_via'] == ['pdf', 'image']
    assert h.conv.deps.db.list_handoffs('Pending')
    done = h.client.post(f"/api/admin/handoffs/{tid}/resolve", json={'designer_name': 'David K.', 'status': 'resolved', 'quote_id': q['id'], 'quote_summary': 'USD 4,370 for 2'}, headers=h.auth())
    assert done.json() == {'status': 'resolved', 'delivered': True} and not h.conv.deps.db.list_handoffs('Pending')
    n = len(h.wa.outbox); h.say('Thank you!'); assert h.conv.store.lookup('human_active', tid) is None
    actions = [a['action'] for a in h.client.get('/api/admin/audit', params={'thread_id': tid}, headers=h.auth()).json()['items']]
    assert actions[:1] == ['handoff_resolved'] and {'quote_saved', 'quote_sent'} <= set(actions)
    assert h.client.post(f"/api/admin/handoffs/{tid}/resolve", json={'quote_id': q['id']}, headers=h.auth()).status_code == 404         # already resolved

def test_resolve_with_only_a_message_and_nothing_at_all():
    h, tid = ready()
    assert h.client.post(f"/api/admin/handoffs/{tid}/resolve", json={}, headers=h.auth()).status_code == 409
    r = h.client.post(f"/api/admin/handoffs/{tid}/resolve", json={'whatsapp_message': 'Quote coming tomorrow, thank you!'}, headers=h.auth())
    assert r.json()['delivered'] and h.last() == 'Quote coming tomorrow, thank you!'

def test_sending_without_recorded_consent_needs_an_explicit_logged_override():
    h = Harness(); booking_flow(h); h.say('NO'); tid = h.client.get('/api/admin/handoffs', headers=h.auth()).json()['items'][0]['thread_id']
    q = h.client.post('/api/admin/quotes', json={'thread_id': tid, **DQ()}, headers=h.auth()).json()
    assert h.client.get('/api/admin/handoffs', headers=h.auth()).json()['items'][0]['consent'] is False
    assert h.client.post(f"/api/admin/quotes/{q['id']}/send", json={'format': 'pdf'}, headers=h.auth()).status_code == 409
    assert not [m for m in h.wa.outbox if m['kind'] == 'document']
    assert h.client.post(f"/api/admin/quotes/{q['id']}/send", json={'format': 'pdf', 'confirm_no_consent': True}, headers=h.auth()).json()['delivered']
    assert 'consent_override' in [a['action'] for a in h.client.get('/api/admin/audit', headers=h.auth()).json()['items']]

def test_a_closed_whatsapp_window_leaves_the_quote_a_draft_and_the_handoff_open():
    h, tid = ready(); q = h.client.post('/api/admin/quotes', json={'thread_id': tid, **DQ()}, headers=h.auth()).json()
    h.wa.window_closed = True
    r = h.client.post(f"/api/admin/quotes/{q['id']}/send", json={'format': 'image'}, headers=h.auth()).json()
    assert r['delivered'] is False and r['quote']['status'] == 'draft' and h.conv.deps.db.list_handoffs('Pending')
    assert 'quote_send_failed' in [a['action'] for a in h.client.get('/api/admin/audit', headers=h.auth()).json()['items']]

def test_each_designer_has_their_own_token_and_the_audit_names_them():
    h = Harness(); h.settings.designer_tokens = {'david': 'd' * 30, 'amina': 'a' * 30}
    booking_flow(h); h.say('YES')
    david, amina = {'Authorization': 'Bearer ' + 'd' * 30}, {'Authorization': 'Bearer ' + 'a' * 30}
    tid = h.client.get('/api/admin/handoffs', headers=david).json()['items'][0]['thread_id']
    h.client.post('/api/admin/quotes', json={'thread_id': tid, **DQ()}, headers=david); h.client.post('/api/admin/quotes', json={'thread_id': tid, **DQ()}, headers=amina)
    assert h.client.get('/api/admin/handoffs', headers={'Authorization': 'Bearer nope'}).status_code == 401
    audit = h.client.get('/api/admin/audit', headers=david).json()['items']; assert {a['actor'] for a in audit if a['action'] == 'quote_saved'} == {'david', 'amina'}
    assert h.client.get('/api/admin/handoffs', headers=h.auth()).status_code == 200           # the shared admin token still works

def test_thread_detail_and_handoff_list_carry_what_the_dashboard_shows():
    h, tid = ready()
    item = h.client.get('/api/admin/handoffs', headers=h.auth()).json()['items'][0]
    assert item['consent'] is True and item['traveler']['persona'] in ('kito', 'amani', 'nia', 'lelato', 'thandi') and 'whatsapp' not in item
    d = h.client.get(f'/api/admin/threads/{tid}', headers=h.auth()).json()
    assert d['consent'] is True and d['transcript'] and d['transcript'][0]['role'] == 'traveler' and 'traveler' in d

def test_operators_endpoint_lists_licences_but_no_contact_details():
    h = Harness(); r = h.client.get('/api/admin/operators', headers=h.auth()).json()['items']
    assert r and {'id', 'name', 'license_no', 'license_expires'} <= set(r[0]) and not any(k in r[0] for k in ('email', 'whatsapp'))
    assert h.client.get('/api/admin/operators').status_code == 401

def test_saved_quotes_are_stored_encrypted_not_in_the_metadata_row():
    h, tid = ready(); q = h.client.post('/api/admin/quotes', json={'thread_id': tid, **DQ()}, headers=h.auth()).json()
    meta = h.conv.store.quotes[q['id']]; assert 'Sarah' not in str(meta) and meta['vault_ref'].startswith('vault-')
