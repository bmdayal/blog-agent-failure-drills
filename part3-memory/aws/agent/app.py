"""A Strands agent, hosted on AgentCore Runtime, that quotes a book and charges it.

The agent's memory of the price is a record your own code saves with the
version of each source record. The model never sees the versions and never
supplies the amount: it only decides when to quote and when to charge.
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
    "You help a bookstore customer buy a book. Use get_quote to look up a "
    "total and tell the customer. Call charge_quote only after the customer "
    "says yes to that total. If the status is STALE, nothing was charged: tell "
    "the customer the new total and ask again. Only CHARGED means the charge "
    "happened. For UNKNOWN, say the result is not confirmed yet.")

app = BedrockAgentCoreApp()


def lambda_client():
    return boto3.client("lambda", config=Config(
        read_timeout=15, retries={"total_max_attempts": 1}))


def call_shop(event, client):
    unknown = {"status": "UNKNOWN"}
    try:
        response = client.invoke(FunctionName=os.environ["SHOP_FUNCTION"],
                                 Payload=json.dumps(event))
        if "FunctionError" in response:
            return unknown
        return json.loads(response["Payload"].read())
    except (BotoCoreError, ClientError):      # no answer: the charge may have happened
        logging.exception("shop call failed: %s", event.get("action"))
        return unknown


@tool(context=True)
def get_quote(book: str, tool_context: ToolContext) -> dict:
    """Look up the current total for a book, after any discount."""
    return call_shop({"action": "quote", "book": book,
                      "session_id": tool_context.invocation_state["session_id"]},
                     lambda_client())


@tool(context=True)
def charge_quote(tool_context: ToolContext) -> dict:
    """Charge the total from the latest quote. Takes no arguments.
    Calling it again for the same quote never charges twice."""
    return call_shop({"action": "charge",
                      "session_id": tool_context.invocation_state["session_id"]},
                     lambda_client())


def answer(prompt, session_id, model=None, agent=None):
    # Keep one agent per customer session, so the conversation continues.
    agent = agent or Agent(model=model or os.environ.get("MODEL_ID"),
                           tools=[get_quote, charge_quote],
                           system_prompt=SYSTEM_PROMPT, callback_handler=None)
    reply = str(agent(prompt, invocation_state={"session_id": session_id})).strip()
    return reply, agent


AGENTS = {}   # never trimmed and not safe for two requests on one session: use a session store


@app.entrypoint
def handle(payload):
    session_id = payload.get("session_id")     # set by your application
    if not isinstance(session_id, str) or not session_id or "#" in session_id:
        return {"error": "session_id is required"}
    reply, agent = answer(str(payload.get("prompt", "")), session_id,
                          agent=AGENTS.get(session_id))
    AGENTS[session_id] = agent
    return {"reply": reply}


if __name__ == "__main__":
    app.run()
