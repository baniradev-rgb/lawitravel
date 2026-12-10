"""PAYMENT SANDBOX. Mimics a hosted payment page plus signed webhooks.
In production use your gateway's hosted, tokenized checkout and verify its
webhook signatures: no card data ever touches the agents."""
import hashlib, hmac, json, uuid

SECRET = b'sandbox-secret-change-me'


class PaymentSandbox:
    def __init__(self):
        self.links = {}
        self._by_key = {}
        self.refunds = []

    def create_payment_link(self, booking_id, amount, currency, idempotency_key):
        if idempotency_key in self._by_key:
            return self._by_key[idempotency_key]
        link = dict(link_id=f'PL-{uuid.uuid4().hex[:8]}', booking_id=booking_id,
                    amount=round(float(amount), 2), currency=currency, status='open')
        link['url'] = f"https://sandbox.pay.example/{link['link_id']}"
        self.links[link['link_id']] = link
        self._by_key[idempotency_key] = link
        return link

    def simulate_webhook(self, link_id, status='paid', amount=None):
        link = self.links[link_id]
        payload = json.dumps(dict(link_id=link_id, status=status,
                                  amount=amount if amount is not None else link['amount']),
                             sort_keys=True)
        return payload, self.sign(payload)

    @staticmethod
    def sign(payload: str) -> str:
        return hmac.new(SECRET, payload.encode(), hashlib.sha256).hexdigest()

    @staticmethod
    def verify_webhook(payload: str, signature: str) -> bool:
        return hmac.compare_digest(PaymentSandbox.sign(payload), signature or '')

    def refund(self, link_id):
        self.refunds.append(link_id)
        self.links[link_id]['status'] = 'refunded'
        return dict(link_id=link_id, status='refunded')
