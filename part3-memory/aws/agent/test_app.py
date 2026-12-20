"""Runs the real Strands tool loop with a scripted model. No Bedrock calls."""
import io
import json
import os
import unittest
from unittest import mock

from botocore.exceptions import ReadTimeoutError
from strands.models import Model

import app

os.environ.setdefault("SHOP_FUNCTION", "shop-tools")


class ScriptedModel(Model):
    """Plays a fixed script: each step is ('tool', name, input) or ('text', words)."""

    def __init__(self, *script):
        self.script, self.seen = list(script), []

    def update_config(self, **config):
        pass

    def get_config(self):
        return {}

    async def structured_output(self, *args, **kwargs):
        raise NotImplementedError
        yield

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        self.seen.append((list(messages), tool_specs, system_prompt))
        kind, *rest = self.script.pop(0)
        yield {"messageStart": {"role": "assistant"}}
        if kind == "tool":
            name, tool_input = rest
            yield {"contentBlockStart": {"start": {"toolUse": {
                "toolUseId": f"t{len(self.seen)}", "name": name}}}}
            yield {"contentBlockDelta": {"delta": {"toolUse": {
                "input": json.dumps(tool_input)}}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "tool_use"}}
        else:
            yield {"contentBlockDelta": {"delta": {"text": rest[0]}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "end_turn"}}


def fake_lambda(*replies):
    client = mock.Mock()
    client.invoke.side_effect = [
        {"Payload": io.BytesIO(json.dumps(r).encode())} for r in replies]
    return client


def sent(client):
    return [json.loads(c.kwargs["Payload"]) for c in client.invoke.call_args_list]


class AgentTests(unittest.TestCase):
    def run_agent(self, client, model, prompt="I want BOOK-1.", agent=None):
        with mock.patch.object(app, "lambda_client", lambda: client):
            return app.answer(prompt, "S-1", model=model, agent=agent)

    def test_model_never_sees_the_session_or_the_versions(self):
        client = fake_lambda({"status": "QUOTED", "total": 25})
        model = ScriptedModel(("tool", "get_quote", {"book": "BOOK-1"}), ("text", "$25."))
        self.run_agent(client, model)
        seen = json.dumps(model.seen, default=str)
        self.assertNotIn("S-1", seen)
        self.assertNotIn("version", seen)
        specs = {s["name"]: s["inputSchema"]["json"]["properties"]
                 for s in model.seen[0][1]}
        self.assertEqual(specs, {"get_quote": {"book": mock.ANY}, "charge_quote": {}})

    def test_model_cannot_override_the_session(self):
        client = fake_lambda({"status": "CHARGED", "amount": 25})
        model = ScriptedModel(("tool", "charge_quote", {"session_id": "S-999", "total": 1}),
                              ("text", "Done."))
        self.run_agent(client, model)
        self.assertEqual(sent(client), [{"action": "charge", "session_id": "S-1"}])

    def test_quote_then_charge_in_two_turns(self):
        client = fake_lambda({"status": "QUOTED", "total": 25},
                             {"status": "CHARGED", "amount": 25})
        model = ScriptedModel(("tool", "get_quote", {"book": "BOOK-1"}), ("text", "$25. OK?"),
                              ("tool", "charge_quote", {}), ("text", "Charged $25."))
        _, agent = self.run_agent(client, model)
        reply, _ = self.run_agent(client, model, "Yes.", agent=agent)
        self.assertEqual(reply, "Charged $25.")
        self.assertEqual([c["action"] for c in sent(client)], ["quote", "charge"])

    def test_stale_status_reaches_the_model(self):
        stale = {"status": "STALE", "changed": ["discount"], "current_total": 30}
        client = fake_lambda(stale)
        model = ScriptedModel(("tool", "charge_quote", {}), ("text", "It is $30 now."))
        self.run_agent(client, model)
        self.assertIn("STALE", json.dumps(model.seen[1][0], default=str))
        self.assertIn("30", json.dumps(model.seen[1][0], default=str))

    def test_timeout_is_unknown_not_failed(self):
        client = mock.Mock()
        client.invoke.side_effect = ReadTimeoutError(endpoint_url="https://x.invalid")
        with self.assertLogs():
            self.assertEqual(app.call_shop({"action": "charge"}, client),
                             {"status": "UNKNOWN"})

    def test_function_error_is_unknown(self):
        client = mock.Mock()
        client.invoke.return_value = {"FunctionError": "Unhandled"}
        self.assertEqual(app.call_shop({"action": "charge"}, client), {"status": "UNKNOWN"})

    def test_missing_session_is_refused(self):
        self.assertIn("error", app.handle({"prompt": "hi"}))


if __name__ == "__main__":
    unittest.main()
