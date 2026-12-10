"""Outbound HTTP clients, checked against a mocked transport: the exact requests they build and how
they treat errors. This proves what WE send; it cannot prove Meta accepts it (test with Meta's test number)."""
import json
import httpx, pytest
from lawi.service.whatsapp import WhatsAppClient, WindowClosed, SendError
from lawi.notify import WebhookLeadSender, WebhookDesignerNotifier
from lawi.operators import Operator


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def recorder(status=200, body=None):
    calls = []
    def handler(req):
        calls.append({'url': str(req.url), 'auth': req.headers.get('authorization'), 'json': json.loads(req.content)})
        return httpx.Response(status, json=body or {'messages': [{'id': 'wamid.x'}]})
    return calls, handler


def test_text_message_request_shape():
    calls, h = recorder(); wa = WhatsAppClient('TOKEN', 'PNID', 'v21.0', client=client(h))
    wa.send('+254712345678', 'Hello', [])
    c = calls[0]
    assert c['url'] == 'https://graph.facebook.com/v21.0/PNID/messages' and c['auth'] == 'Bearer TOKEN'
    assert c['json'] == {'messaging_product': 'whatsapp', 'to': '254712345678', 'type': 'text', 'text': {'body': 'Hello'}}

def test_one_to_three_options_become_reply_buttons_with_truncated_titles():
    calls, h = recorder(); wa = WhatsAppClient('T', 'P', client=client(h))
    wa.send('+1', 'Pick', ['Yes, continue', 'Not now', 'An extremely long option title'])
    i = calls[0]['json']['interactive']
    assert calls[0]['json']['type'] == 'interactive' and i['type'] == 'button' and i['body'] == {'text': 'Pick'}
    titles = [b['reply']['title'] for b in i['action']['buttons']]
    assert titles == ['Yes, continue', 'Not now', 'An extremely long op'] and all(len(t) <= 20 for t in titles)
    assert [b['reply']['id'] for b in i['action']['buttons']] == ['opt0', 'opt1', 'opt2']

def test_four_to_ten_options_become_a_list_and_more_become_plain_text():
    calls, h = recorder(); wa = WhatsAppClient('T', 'P', client=client(h))
    wa.send('+1', 'Language?', [f'Option number {i} is long enough' for i in range(6)])
    i = calls[0]['json']['interactive']; rows = i['action']['sections'][0]['rows']
    assert i['type'] == 'list' and len(rows) == 6 and all(len(r['title']) <= 24 for r in rows)
    wa.send('+1', 'Too many', [str(n) for n in range(11)]); assert calls[1]['json']['type'] == 'text'

def test_long_bodies_are_split_so_interactive_limits_are_respected():
    calls, h = recorder(); wa = WhatsAppClient('T', 'P', client=client(h))
    wa.send('+1', 'x' * 1500, ['Yes', 'No'])
    assert [c['json']['type'] for c in calls] == ['text', 'interactive'] and calls[1]['json']['interactive']['body']['text'] == 'Choose an option:'
    wa.send_text('+1', 'y' * 5000); assert len(calls[-1]['json']['text']['body']) == 4096

def test_template_request_shape():
    calls, h = recorder(); WhatsAppClient('T', 'P', client=client(h)).send_template('+254700000000', 'plan_ready', 'en')
    assert calls[0]['json'] == {'messaging_product': 'whatsapp', 'to': '254700000000', 'type': 'template',
                                'template': {'name': 'plan_ready', 'language': {'code': 'en'}}}

def test_error_mapping_window_closed_versus_other_failures():
    _, closed = recorder(400, {'error': {'code': 131047, 'message': 're-engagement'}})
    with pytest.raises(WindowClosed): WhatsAppClient('T', 'P', client=client(closed)).send_text('+1', 'x')
    _, other = recorder(400, {'error': {'code': 100, 'message': 'secret details with 254712345678'}})
    with pytest.raises(SendError) as e: WhatsAppClient('T', 'P', client=client(other)).send_text('+1', 'x')
    assert '254712345678' not in str(e.value) and 'secret' not in str(e.value)               # error text never carries Meta's message
    _, down = recorder(500, {})
    with pytest.raises(SendError): WhatsAppClient('T', 'P', client=client(down)).send_text('+1', 'x')

OP = Operator('OP-1', 'Operator One', ['KE'], 'L', '2030-12-31', email='ops@example.com')
LEAD = {'lead_id': 'L-1', 'name': 'Sam Carter', 'whatsapp': '+14155550100'}

def test_lead_webhook_posts_operator_and_lead_and_reports_failures():
    calls, h = recorder(200, {}); assert WebhookLeadSender('https://hooks.example.com/lead', client=client(h)).send(OP, LEAD) is True
    assert calls[0]['json']['operator']['email'] == 'ops@example.com' and calls[0]['json']['lead']['lead_id'] == 'L-1'
    _, bad = recorder(500, {}); assert WebhookLeadSender('https://x', client=client(bad)).send(OP, LEAD) is False
    def boom(req): raise httpx.ConnectError('down')
    assert WebhookLeadSender('https://x', client=client(boom)).send(OP, LEAD) is False        # a network error never crashes the conversation

def test_designer_alert_text_has_no_traveler_details_and_failures_are_swallowed():
    calls, h = recorder(200, {})
    WebhookDesignerNotifier('https://hooks.slack.test/x', 'https://api.test/admin/queue', client=client(h)).alert('wa-abcdef0123456789', 'designer_review', {'market': 'A', 'flags': ['health']})
    text = calls[0]['json']['text']
    assert 'designer review needed' in text and 'market A' in text and 'https://api.test/admin/queue' in text
    assert 'health' not in text and 'Sam' not in text
    def boom(req): raise httpx.ConnectError('down')
    WebhookDesignerNotifier('https://x', client=client(boom)).alert('t', 'k', {})              # must not raise
