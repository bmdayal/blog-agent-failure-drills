"""A Strands agent, hosted on AgentCore Runtime, whose every read is written to a lineage record.

The application makes the answer ID. The model never sees it, and the tool function writes
each read to the lineage table before it returns the data.
"""
import json
import logging
import os
import uuid

import boto3
from bedrock_agentcore.runtime import BedrockAgentCoreApp
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from strands import Agent, ToolContext, tool

SYSTEM_PROMPT = (
    "You answer bookstore customers about returns and orders. Use get_order and search_policy, "
    "and answer only from what they return. If a tool returns UNAVAILABLE, say you cannot check "
    "right now.")

app = BedrockAgentCoreApp()


def lambda_client():
    return boto3.client("lambda", config=Config(
        read_timeout=15, retries={"total_max_attempts": 1}))


def call_tools(event, client):
    try:
        response = client.invoke(FunctionName=os.environ["TOOLS_FUNCTION"], Payload=json.dumps(event))
        if "FunctionError" in response:
            return {"status": "UNAVAILABLE"}
        return json.loads(response["Payload"].read())
    except (BotoCoreError, ClientError):
        logging.exception("tool call failed: %s", event.get("action"))
        return {"status": "UNAVAILABLE"}


@tool(context=True)
def get_order(order_id: str, tool_context: ToolContext) -> dict:
    """Look up one order by its number."""
    return call_tools({"action": "get_order", "order_id": order_id,
                       "answer_id": tool_context.invocation_state["answer_id"]}, lambda_client())


@tool(context=True)
def search_policy(query: str, tool_context: ToolContext) -> dict:
    """Search the returns policy."""
    return call_tools({"action": "search_policy", "query": query,
                       "answer_id": tool_context.invocation_state["answer_id"]}, lambda_client())


def answer(prompt, answer_id, model=None):
    agent = Agent(model=model or os.environ.get("MODEL_ID"), tools=[get_order, search_policy],
                  system_prompt=SYSTEM_PROMPT, callback_handler=None)
    return str(agent(prompt, invocation_state={"answer_id": answer_id})).strip()


@app.entrypoint
def handle(payload):
    answer_id = uuid.uuid4().hex                  # made by the application, one per answer
    reply = answer(str(payload.get("prompt", "")), answer_id)
    recorded = call_tools({"action": "finish", "answer_id": answer_id, "text": reply}, lambda_client())
    return {"reply": reply, "answer_id": answer_id, "recorded": recorded.get("status") == "RECORDED"}


if __name__ == "__main__":
    app.run()
