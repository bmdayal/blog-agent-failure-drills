"""Lambda entry point for the agent's three tools."""
import logging
import os

import boto3
from botocore.config import Config

from access import Denied, TaskTokens
from shop import Shop

TOOLS = ("get_order", "search_orders", "get_note")


def _shop():
    config = Config(connect_timeout=1, read_timeout=2, retries={"total_max_attempts": 1})
    table = boto3.resource("dynamodb", config=config).Table(os.environ["ORDERS_TABLE"])
    return Shop(table, TaskTokens(boto3.client("kms", config=config), os.environ["TOKEN_KEY_ID"]))


def handler(event, context):
    tool, arg = event.get("tool"), str(event.get("arg", ""))
    if tool not in TOOLS:
        return {"status": "REJECTED"}
    try:
        return {"status": "OK", "records": getattr(_shop(), tool)(event.get("token", ""), arg)}
    except Denied as reason:
        logging.warning("denied %s: %s", tool, reason)   # the reason stays in the log
        return {"status": "DENIED"}                      # the agent only learns "no"
