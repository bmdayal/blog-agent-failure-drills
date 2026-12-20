"""Runs the real Strands tool loop with a scripted model. No Bedrock calls."""
import io
import json
import os
import unittest
from unittest import mock

from botocore.exceptions import ReadTimeoutError
from strands.models import Model

import app

os.environ.setdefault("TOOLS_FUNCTION", "lineage-tools")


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
            yield {"contentBlockStart": {"start": {"toolUse": {"toolUseId": f"t{len(self.seen)}", "name": name}}}}
            yield {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(tool_input)}}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "tool_use"}}
        else:
            yield {"contentBlockDelta": {"delta": {"text": rest[0]}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "end_turn"}}


def fake_lambda(*replies):
    client = mock.Mock()
    client.invoke.side_effect = [{"Payload": io.BytesIO(json.dumps(r).encode())} for r in replies]
    return client


def sent(client):
    return [json.loads(c.kwargs["Payload"]) for c in client.invoke.call_args_list]


class AgentTests(unittest.TestCase):
    def run_agent(self, client, model):
        with mock.patch.object(app, "lambda_client", lambda: client):
            return app.answer("Can I return my e-book?", "ANSWER-1", model=model)

    def test_every_tool_call_carries_the_answer_id_and_the_model_never_sees_it(self):
        client = fake_lambda({"status": "OK", "order": {"item": "digital"}}, {"status": "OK", "text": "policy"})
        model = ScriptedModel(("tool", "get_order", {"order_id": "O1"}),
                              ("tool", "search_policy", {"query": "return window"}), ("text", "No."))
        self.run_agent(client, model)
        self.assertEqual([e["answer_id"] for e in sent(client)], ["ANSWER-1", "ANSWER-1"])
        self.assertNotIn("ANSWER-1", json.dumps(model.seen, default=str))
        specs = {s["name"]: set(s["inputSchema"]["json"]["properties"]) for s in model.seen[0][1]}
        self.assertEqual(specs, {"get_order": {"order_id"}, "search_policy": {"query"}})

    def test_the_model_cannot_choose_the_answer_id(self):
        client = fake_lambda({"status": "OK", "order": {}})
        model = ScriptedModel(("tool", "get_order", {"order_id": "O1", "answer_id": "FORGED"}), ("text", "ok"))
        self.run_agent(client, model)
        self.assertEqual(sent(client)[0]["answer_id"], "ANSWER-1")

    def test_the_final_answer_is_recorded_once_by_the_application(self):
        client = fake_lambda({"status": "RECORDED"})
        with mock.patch.object(app, "lambda_client", lambda: client), \
                mock.patch.object(app, "answer", return_value="No, it cannot be returned."):
            result = app.handle({"prompt": "Can I return my e-book?"})
        (event,) = sent(client)
        self.assertEqual((event["action"], event["text"]), ("finish", "No, it cannot be returned."))
        self.assertEqual(event["answer_id"], result["answer_id"])
        self.assertTrue(result["recorded"])

    def test_a_failed_recording_is_reported(self):
        client = fake_lambda({"status": "UNAVAILABLE"})
        with mock.patch.object(app, "lambda_client", lambda: client), mock.patch.object(app, "answer", return_value="x"):
            self.assertFalse(app.handle({"prompt": "hi"})["recorded"])

    def test_a_timeout_is_unavailable_not_data(self):
        client = mock.Mock()
        client.invoke.side_effect = ReadTimeoutError(endpoint_url="https://x.invalid")
        with self.assertLogs():
            self.assertEqual(app.call_tools({"action": "get_order"}, client), {"status": "UNAVAILABLE"})

    def test_a_function_error_is_unavailable(self):
        client = mock.Mock()
        client.invoke.return_value = {"FunctionError": "Unhandled"}
        self.assertEqual(app.call_tools({"action": "get_order"}, client), {"status": "UNAVAILABLE"})


if __name__ == "__main__":
    unittest.main()
