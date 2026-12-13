import io
import unittest

import boto3
from botocore.exceptions import ReadTimeoutError
from moto import mock_aws

from agent_client import lambda_tool, new_refund, send
from payments import FakeProvider
from refund_tool import process


@mock_aws
class RefundToolTests(unittest.TestCase):
    def setUp(self):
        db = boto3.resource("dynamodb", region_name="us-east-1")
        self.table = db.create_table(
            TableName="refunds", BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "op_key", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "op_key", "AttributeType": "S"}])
        self.request = new_refund("ORDER-1", 2500)

    def run_tool(self, provider, request=None):
        return process(self.table, provider, request or self.request)

    def test_repeat_pays_once(self):
        provider = FakeProvider()
        first = self.run_tool(provider)
        self.assertEqual(first, self.run_tool(provider))
        self.assertEqual(len(provider.paid), 1)

    def test_lost_provider_reply_stays_pending_then_completes(self):
        provider = FakeProvider(lose_replies=1)
        self.assertEqual(self.run_tool(provider), {"status": "UNKNOWN"})
        key = {"op_key": self.request["op_key"]}
        self.assertEqual(self.table.get_item(Key=key)["Item"]["status"], "PENDING")
        self.assertEqual(self.run_tool(provider)["status"], "DONE")
        self.assertEqual(len(provider.paid), 1)

    def test_same_key_with_other_amount_is_rejected(self):
        provider = FakeProvider()
        self.run_tool(provider)
        changed = dict(self.request, amount_cents=4000)
        self.assertEqual(self.run_tool(provider, changed)["status"], "REJECTED")
        self.assertEqual(len(provider.paid), 1)

    def test_agent_retries_after_a_lost_tool_reply(self):
        provider, calls = FakeProvider(), []

        def call_tool(request):
            reply = self.run_tool(provider, request)
            calls.append(reply)
            if len(calls) == 1:
                raise TimeoutError
            return reply

        self.assertEqual(send(call_tool, self.request, base_delay=0)["status"], "DONE")
        self.assertEqual((len(calls), len(provider.paid)), (2, 1))

    def test_bad_amounts_are_rejected_before_any_write(self):
        provider = FakeProvider()
        for bad in (-500, 0, 24.99, "2500", True, None):
            reply = self.run_tool(provider, dict(self.request, amount_cents=bad))
            self.assertEqual(reply["status"], "REJECTED", bad)
        self.assertEqual(provider.paid, {})
        self.assertEqual(self.table.scan()["Count"], 0)

    def test_boto3_timeout_and_function_error_are_retried(self):
        class StubLambda:
            calls = 0

            def invoke(self, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    raise ReadTimeoutError(endpoint_url="https://example.com")
                if self.calls == 2:
                    return {"FunctionError": "Unhandled"}
                return {"Payload": io.BytesIO(b'{"status": "DONE"}')}

        stub = StubLambda()
        reply = send(lambda_tool("refund-tool", stub), self.request, base_delay=0)
        self.assertEqual((reply["status"], stub.calls), ("DONE", 3))


if __name__ == "__main__":
    unittest.main()
