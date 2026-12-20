"""Two Lambda entry points. The agent can only ask. Erasing is a separate function
that your privacy request workflow calls, with its own role."""
import os

import boto3
from botocore.config import Config

from erasure import World


def _world():
    config = Config(retries={"total_max_attempts": 3})
    reindex = lambda: None
    if os.environ.get("KNOWLEDGE_BASE_ID"):
        agent = boto3.client("bedrock-agent", config=config)
        reindex = lambda: agent.start_ingestion_job(
            knowledgeBaseId=os.environ["KNOWLEDGE_BASE_ID"], dataSourceId=os.environ["DATA_SOURCE_ID"])
    memory = boto3.client("bedrock-agentcore", config=config) if os.environ.get("MEMORY_ID") else None
    return World(boto3.resource("dynamodb", config=config), boto3.client("s3", config=config),
                 os.environ["DOCUMENTS_BUCKET"], memory, os.environ.get("MEMORY_ID"), reindex,
                 os.environ.get("TABLE_PREFIX", ""))


def ask_handler(event, context):
    return {"answer": _world().ask(str(event.get("question", "")))}


def erase_handler(event, context):
    subject = event.get("subject")
    if not isinstance(subject, str) or not subject or "#" in subject or "/" in subject:
        return {"status": "REJECTED"}
    _world().erase(subject)
    return {"status": "ERASED", "subject": subject}
