"""Outbound notifications. Designer alerts carry NO traveler details (they point to the console).
Referral leads DO carry the consented traveler details, so they go only to the operator channel."""
import logging

log = logging.getLogger('lawi')


class RecordingLeadSender:
    """Development and tests: records leads instead of sending them. Dedupes by lead_id."""
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def send(self, operator, lead) -> bool:
        if self.fail:
            return False
        if any(s['lead']['lead_id'] == lead['lead_id'] for s in self.sent):
            return True
        self.sent.append({'operator': operator.id, 'lead': lead})
        return True


class WebhookLeadSender:
    """POSTs the lead as JSON to a URL you control (an email service, Zapier, Make or your own CRM).
    The operator's contact is included so the receiving workflow can route it. Returns False on any
    failure, so the lead is kept and can be retried from the console."""
    def __init__(self, url, client=None, timeout=10.0):
        import httpx
        self.url, self.client, self.timeout = url, client or httpx.Client(), timeout

    def send(self, operator, lead) -> bool:
        try:
            r = self.client.post(self.url, json={'operator': {'id': operator.id, 'name': operator.name, 'email': operator.email,
                                                              'whatsapp': operator.whatsapp}, 'lead': lead}, timeout=self.timeout)
            return r.status_code < 300
        except Exception as e:                     # network errors must not crash the conversation
            log.warning('lead_send_failed lead_id=%s error=%s', lead.get('lead_id'), type(e).__name__)
            return False


class RecordingDesignerNotifier:
    def __init__(self):
        self.alerts = []
    def alert(self, thread_id, kind, summary):
        self.alerts.append({'thread_id': thread_id, 'kind': kind, 'summary': summary})


class LogDesignerNotifier:
    def alert(self, thread_id, kind, summary):
        log.info('designer_alert kind=%s thread=%s summary=%s', kind, thread_id, summary)


class WebhookDesignerNotifier:
    """Slack-compatible incoming webhook ({'text': ...}). Text has no names, numbers or messages."""
    def __init__(self, url, console_url='', client=None):
        import httpx
        self.url, self.console_url, self.client = url, console_url, client or httpx.Client()

    def alert(self, thread_id, kind, summary):
        text = f"Lawi: {kind.replace('_', ' ')} needed (thread {thread_id[:11]}, market {summary.get('market')}). {self.console_url}"
        try:
            self.client.post(self.url, json={'text': text}, timeout=10.0)
        except Exception as e:
            log.warning('designer_alert_failed error=%s', type(e).__name__)
