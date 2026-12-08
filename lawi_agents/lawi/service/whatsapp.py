"""WhatsApp Cloud API adapter: signature check, inbound parsing, outbound sending.
Meta changes this API over time. Check the current docs for the Graph API version and message formats."""
import hashlib, hmac, json, time
from dataclasses import dataclass


class WindowClosed(Exception):
    """The 24 hour customer-service window is closed: only an approved template can be sent."""


class SendError(Exception):
    pass


@dataclass
class Inbound:
    msg_id: str
    sender: str            # E.164 with a leading +
    kind: str              # 'text' (also button and list replies) or the raw type: audio, image, ...
    text: str
    referral: dict         # click-to-WhatsApp ad data, if any
    ts: int


def sign_payload(raw: bytes, secret: str) -> str:
    return 'sha256=' + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def verify_signature(raw: bytes, header, secret: str) -> bool:
    """X-Hub-Signature-256 over the RAW body. Constant-time compare. No secret means reject."""
    if not secret or not header or not header.startswith('sha256='):
        return False
    return hmac.compare_digest(sign_payload(raw, secret), header)


def parse_webhook(payload: dict):
    out = []
    for entry in payload.get('entry', []) or []:
        for change in entry.get('changes', []) or []:
            for m in (change.get('value') or {}).get('messages', []) or []:
                kind, text = m.get('type', 'unknown'), ''
                if kind == 'text':
                    text = (m.get('text') or {}).get('body', '')
                elif kind == 'interactive':
                    i = m.get('interactive') or {}
                    text = (i.get('button_reply') or i.get('list_reply') or {}).get('title', ''); kind = 'text'
                elif kind == 'button':
                    text = (m.get('button') or {}).get('text', ''); kind = 'text'
                out.append(Inbound(m.get('id', ''), '+' + str(m.get('from', '')).lstrip('+'), kind, text,
                                   m.get('referral') or {}, int(m.get('timestamp') or 0)))
    return sorted(out, key=lambda x: x.ts)


def build_text_payload(sender_digits, text, msg_id, phone_number_id='PNID', ts=None, referral=None, kind='text'):
    """A realistic inbound webhook body, for tests and the local simulator."""
    msg = {'from': sender_digits, 'id': msg_id, 'timestamp': str(ts or int(time.time())), 'type': kind}
    if kind == 'text': msg['text'] = {'body': text}
    if referral: msg['referral'] = referral
    return {'object': 'whatsapp_business_account', 'entry': [{'id': 'WABA', 'changes': [{'field': 'messages', 'value': {
        'messaging_product': 'whatsapp', 'metadata': {'phone_number_id': phone_number_id}, 'messages': [msg]}}]}]}


class WhatsAppClient:
    def __init__(self, token, phone_number_id, version='v21.0', client=None):
        import httpx
        self.token, self.pnid, self.version = token, phone_number_id, version
        self.client = client or httpx.Client()

    def _post(self, body):
        url = f'https://graph.facebook.com/{self.version}/{self.pnid}/messages'
        r = self.client.post(url, json=body, headers={'Authorization': f'Bearer {self.token}'}, timeout=15.0)
        if r.status_code >= 400:
            try: code = (r.json().get('error') or {}).get('code')
            except Exception: code = None
            if code == 131047:                 # re-engagement message: window closed
                raise WindowClosed()
            raise SendError(f'whatsapp send failed: http {r.status_code}, code {code}')
        return r.json()

    @staticmethod
    def _to(number):
        return number.lstrip('+')

    def send_text(self, to, body):
        return self._post({'messaging_product': 'whatsapp', 'to': self._to(to), 'type': 'text', 'text': {'body': body[:4096]}})

    def send_template(self, to, name, lang='en'):
        return self._post({'messaging_product': 'whatsapp', 'to': self._to(to), 'type': 'template',
                           'template': {'name': name, 'language': {'code': lang}}})

    def send_document(self, to, data: bytes, filename, caption=''):
        """Upload the file to WhatsApp media, then send it as a document message."""
        up = self.client.post(f'https://graph.facebook.com/{self.version}/{self.pnid}/media',
                              headers={'Authorization': f'Bearer {self.token}'}, data={'messaging_product': 'whatsapp', 'type': 'application/pdf'},
                              files={'file': (filename, data, 'application/pdf')}, timeout=30.0)
        if up.status_code >= 400: raise SendError(f'whatsapp media upload failed: http {up.status_code}')
        media_id = up.json().get('id')
        return self._post({'messaging_product': 'whatsapp', 'to': self._to(to), 'type': 'document',
                           'document': {'id': media_id, 'filename': filename, 'caption': caption[:1024]}})

    def send_image(self, to, data: bytes, filename, caption=''):
        up = self.client.post(f'https://graph.facebook.com/{self.version}/{self.pnid}/media',
                              headers={'Authorization': f'Bearer {self.token}'}, data={'messaging_product': 'whatsapp', 'type': 'image/png'},
                              files={'file': (filename, data, 'image/png')}, timeout=30.0)
        if up.status_code >= 400: raise SendError(f'whatsapp media upload failed: http {up.status_code}')
        return self._post({'messaging_product': 'whatsapp', 'to': self._to(to), 'type': 'image',
                           'image': {'id': up.json().get('id'), 'caption': caption[:1024]}})

    def send(self, to, body, options=None):
        """Reply buttons for 1 to 3 options, a list for 4 to 10, plain text otherwise."""
        options = [o for o in (options or []) if o]
        if options and len(body) > 1024:       # interactive bodies are limited: send the text, then the choices
            self.send_text(to, body); body = 'Choose an option:'
        if 1 <= len(options) <= 3:
            return self._post({'messaging_product': 'whatsapp', 'to': self._to(to), 'type': 'interactive', 'interactive': {
                'type': 'button', 'body': {'text': body}, 'action': {'buttons': [
                    {'type': 'reply', 'reply': {'id': f'opt{i}', 'title': o[:20]}} for i, o in enumerate(options)]}}})
        if 4 <= len(options) <= 10:
            return self._post({'messaging_product': 'whatsapp', 'to': self._to(to), 'type': 'interactive', 'interactive': {
                'type': 'list', 'body': {'text': body}, 'action': {'button': 'Choose', 'sections': [
                    {'title': 'Options', 'rows': [{'id': f'opt{i}', 'title': o[:24]} for i, o in enumerate(options)]}]}}})
        return self.send_text(to, body)


class RecordingClient:
    """Development and tests: records what would be sent. Can simulate a closed window."""
    def __init__(self, window_closed=False):
        self.outbox, self.window_closed = [], window_closed

    def send(self, to, body, options=None):
        if self.window_closed: raise WindowClosed()
        self.outbox.append({'to': to, 'kind': 'text', 'body': body, 'options': list(options or [])})

    def send_text(self, to, body):
        self.send(to, body)

    def send_document(self, to, data, filename, caption=''):
        if self.window_closed: raise WindowClosed()
        self.outbox.append({'to': to, 'kind': 'document', 'body': caption, 'filename': filename, 'bytes': len(data), 'options': []})

    def send_image(self, to, data, filename, caption=''):
        if self.window_closed: raise WindowClosed()
        self.outbox.append({'to': to, 'kind': 'image', 'body': caption, 'filename': filename, 'bytes': len(data), 'options': []})

    def send_template(self, to, name, lang='en'):
        self.outbox.append({'to': to, 'kind': 'template', 'body': name, 'options': []})

    def to(self, number):
        return [m for m in self.outbox if m['to'] == number]
