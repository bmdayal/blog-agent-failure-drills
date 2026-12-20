"""Runs the real Strands tool loop with a scripted model. No Bedrock calls."""
import io
import json
import os
import unittest
from unittest import mock

from botocore.exceptions import ReadTimeoutError
from strands.models import Model

import app

os.environ.setdefault("ASK_FUNCTION", "ask-tool")


class ScriptedModel(Model):
    """Asks the tool one question, then repeats whatever the tool returned."""

    def __init__(self, question):
        self.question, self.seen = question, []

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
            yield {"contentBlockStart": {"start": {"toolUse": {"toolUseId": "t1", "name": "look_up"}}}}
            yield {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps({"question": self.question})}}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "tool_use"}}
        else:
            yield {"contentBlockDelta": {"delta": {"text": "Done."}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "end_turn"}}


def fake_lambda(answer):
    client = mock.Mock()
    client.invoke.return_value = {"Payload": io.BytesIO(json.dumps({"answer": answer}).encode())}
    return client


class AgentTests(unittest.TestCase):
    def test_the_only_tool_asks_and_cannot_erase(self):
        model = ScriptedModel("Where does Ana Lopez live?")
        with mock.patch.object(app, "lambda_client", lambda: fake_lambda("No record found.")):
            app.answer("Where does Ana live?", model=model)
        self.assertEqual([s["name"] for s in model.seen[0][1]], ["look_up"])

    def test_the_answer_reaches_the_model(self):
        model = ScriptedModel("Where does Ben Carter live?")
        with mock.patch.object(app, "lambda_client", lambda: fake_lambda("9 Oak Road.")):
            app.answer("Where does Ben live?", model=model)
        self.assertIn("9 Oak Road", json.dumps(model.seen[1][0], default=str))

    def test_the_question_goes_to_the_function(self):
        client = fake_lambda("No record found.")
        app.ask_shop("Where does Ana Lopez live?", client)
        self.assertEqual(json.loads(client.invoke.call_args.kwargs["Payload"]),
                         {"question": "Where does Ana Lopez live?"})

    def test_a_timeout_is_not_an_answer(self):
        client = mock.Mock()
        client.invoke.side_effect = ReadTimeoutError(endpoint_url="https://x.invalid")
        with self.assertLogs():
            self.assertEqual(app.ask_shop("q", client), {"answer": "The lookup is unavailable."})

    def test_a_function_error_is_not_an_answer(self):
        client = mock.Mock()
        client.invoke.return_value = {"FunctionError": "Unhandled"}
        self.assertEqual(app.ask_shop("q", client), {"answer": "The lookup is unavailable."})


if __name__ == "__main__":
    unittest.main()
