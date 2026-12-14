"""A Strands agent, hosted on AgentCore Runtime, that starts the order change.

The model decides WHETHER to make the change. The application decides WHICH
change: change_id never appears in the prompt or in the tool's arguments.
"""
import json
import logging
import os

import boto3
from bedrock_agentcore.runtime import BedrockAgentCoreApp
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from strands import Agent, ToolContext, tool

SYSTEM_PROMPT = (
    "You help a bookstore customer with an order change they already confirmed. "
    "Use apply_order_change to make it. Report the status it returns: only "
    "COMPLETED means done. ROLLED_BACK means nothing changed. For REVIEW, "
    "RUNNING or UNKNOWN, say the result is not confirmed yet.")

app = BedrockAgentCoreApp()


def lambda_client():
    # Wait longer than the function's 30s timeout, and do not retry silently.
    return boto3.client("lambda", config=Config(
        read_timeout=35, retries={"total_max_attempts": 1}))


def invoke_workflow(change_id, client):
    unknown = {"status": "UNKNOWN"}
    try:
        response = client.invoke(
            FunctionName=os.environ["WORKFLOW_FUNCTION"],
            Payload=json.dumps({"order_id": change_id}))
        if "FunctionError" in response:       # the function crashed or timed out
            return unknown
        return json.loads(response["Payload"].read())
    except (BotoCoreError, ClientError):      # no answer: it may still have run
        logging.exception("workflow call failed for %s", change_id)
        return unknown


@tool(context=True)
def apply_order_change(tool_context: ToolContext) -> dict:
    """Apply the order change the customer confirmed. Takes no arguments.
    Calling it again is safe: the same change runs once."""
    return invoke_workflow(tool_context.invocation_state["change_id"],
                           lambda_client())


def answer(prompt, change_id, model=None):
    # A new agent per request, so one customer's history never reaches another.
    agent = Agent(model=model or os.environ.get("MODEL_ID"),
                  tools=[apply_order_change], system_prompt=SYSTEM_PROMPT,
                  callback_handler=None)
    return str(agent(prompt, invocation_state={"change_id": change_id})).strip()


@app.entrypoint
def handle(payload):
    change_id = payload.get("change_id")      # set by your application
    if not isinstance(change_id, str) or not change_id or "#" in change_id:
        return {"error": "change_id is required"}
    return {"reply": answer(str(payload.get("prompt", "")), change_id)}


if __name__ == "__main__":
    app.run()
