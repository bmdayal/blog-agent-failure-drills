"""Stand-in for a payment provider that accepts idempotency keys.

In memory only, so it forgets when the process ends. Replace with your provider.
"""


class FakeProvider:
    def __init__(self, lose_replies=0):
        self.paid = {}
        self.lose_replies = lose_replies

    def refund(self, order_id, amount_cents, idempotency_key):
        self.paid.setdefault(idempotency_key, f"rf-{len(self.paid) + 1}")
        if self.lose_replies:
            self.lose_replies -= 1
            raise TimeoutError("paid, but the reply was lost")
        return self.paid[idempotency_key]


_client = FakeProvider()


def client():
    return _client
