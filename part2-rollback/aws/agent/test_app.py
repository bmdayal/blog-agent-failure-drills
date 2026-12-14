"""Runs the real Strands tool loop with a scripted model. No Bedrock calls."""
import io
import json
import os
import unittest
from unittest import mock

from botocore.exceptions import ReadTimeoutError
from strands.models import Model

import app

os.environ.setdefault("WORKFLOW_FUNCTION", "order-workflow")


class ScriptedModel(Model):
    """Asks for the tool once, with whatever arguments we give it, then stops."""

    def __init__(self, tool_input):
        self.tool_input, self.seen = tool_input, []

    def update_config(self, **config):
        pass

    def get_config(self):
        return {}

    async def structured_output(self, *args, **kwargs):
        raise NotImplementedError
        yield

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        self.seen.append((list(messages), tool_specs, system_prompt))
        yield {"messageStart": {"role": "assistant"}}
        if len(self.seen) == 1:
            yield {"contentBlockStart": {"start": {"toolUse": {
                "toolUseId": "t1", "name": "apply_order_change"}}}}
            yield {"contentBlockDelta": {"delta": {"toolUse": {
                "input": json.dumps(self.tool_input)}}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "tool_use"}}
        else:
            yield {"contentBlockDelta": {"delta": {"text": "Finished."}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "end_turn"}}


def fake_lambda(status="COMPLETED", error=None):
    client = mock.Mock()
    if error:
        client.invoke.side_effect = error
    else:
        client.invoke.return_value = {
            "Payload": io.BytesIO(json.dumps({"status": status}).encode())}
    return client


class AgentTests(unittest.TestCase):
    def run_agent(self, client, tool_input=None):
        model = ScriptedModel(tool_input or {})
        with mock.patch.object(app, "lambda_client", lambda: client):
            app.answer("Please swap my book.", "CHG-1", model=model)
        return model

    def sent_id(self, client):
        return json.loads(client.invoke.call_args.kwargs["Payload"])["order_id"]

    def test_model_never_sees_the_id(self):
        model = self.run_agent(fake_lambda())
        self.assertNotIn("CHG-1", json.dumps(model.seen, default=str))
        spec = model.seen[0][1][0]
        self.assertEqual(spec["inputSchema"]["json"]["properties"], {})

    def test_model_cannot_override_the_id(self):
        client = fake_lambda()
        self.run_agent(client, {"change_id": "CHG-999", "order_id": "CHG-999"})
        self.assertEqual(self.sent_id(client), "CHG-1")

    def test_status_reaches_the_model(self):
        model = self.run_agent(fake_lambda("ROLLED_BACK"))
        self.assertIn("ROLLED_BACK", json.dumps(model.seen[1][0], default=str))

    def test_timeout_is_unknown_not_failed(self):
        client = fake_lambda(error=ReadTimeoutError(endpoint_url="https://x.invalid"))
        with self.assertLogs():               # a permissions error must be visible
            self.assertEqual(app.invoke_workflow("CHG-1", client),
                             {"status": "UNKNOWN"})

    def test_function_error_is_unknown(self):
        client = mock.Mock()
        client.invoke.return_value = {"FunctionError": "Unhandled"}
        self.assertEqual(app.invoke_workflow("CHG-1", client), {"status": "UNKNOWN"})

    def test_missing_change_id_is_refused(self):
        self.assertIn("error", app.handle({"prompt": "hi"}))


if __name__ == "__main__":
    unittest.main()
