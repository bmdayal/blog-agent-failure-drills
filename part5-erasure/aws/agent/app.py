"""A Strands agent, hosted on AgentCore Runtime, that answers support questions.

It has one tool, which only asks. There is no erase tool: erasure is a separate
function with its own role, called by your privacy request workflow.
"""
import json
import logging
import os

import boto3
from bedrock_agentcore.runtime import BedrockAgentCoreApp
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from strands import Agent, tool

SYSTEM_PROMPT = (
    "You help with bookstore support questions. Use look_up to find facts, and answer "
    "only from what it returns. If it says 'No record found.', say you have no record.")

app = BedrockAgentCoreApp()


def lambda_client():
    return boto3.client("lambda", config=Config(
        read_timeout=15, retries={"total_max_attempts": 1}))


def ask_shop(question, client):
    try:
        response = client.invoke(FunctionName=os.environ["ASK_FUNCTION"],
                                 Payload=json.dumps({"question": question}))
        if "FunctionError" in response:
            return {"answer": "The lookup is unavailable."}
        return json.loads(response["Payload"].read())
    except (BotoCoreError, ClientError):
        logging.exception("lookup failed")
        return {"answer": "The lookup is unavailable."}


@tool
def look_up(question: str) -> dict:
    """Look up a fact about customers or orders."""
    return ask_shop(question, lambda_client())


def answer(prompt, model=None):
    agent = Agent(model=model or os.environ.get("MODEL_ID"), tools=[look_up],
                  system_prompt=SYSTEM_PROMPT, callback_handler=None)
    return str(agent(prompt)).strip()


@app.entrypoint
def handle(payload):
    return {"reply": answer(str(payload.get("prompt", "")))}


if __name__ == "__main__":
    app.run()
