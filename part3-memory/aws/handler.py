"""Lambda entry point for the agent's two tools: quote a book, charge the quote.

The session ID comes from your application. The model never supplies it, and
never sees the versions that are saved with the quote.
"""
import os

import boto3
from botocore.config import Config

from shop import Shop


def _shop():
    db = boto3.resource("dynamodb", config=Config(
        connect_timeout=1, read_timeout=2, retries={"total_max_attempts": 1}))
    return Shop(db.Table(os.environ["CATALOG_TABLE"]))


def handler(event, context):
    session_id, action = event.get("session_id"), event.get("action")
    if not isinstance(session_id, str) or not session_id or "#" in session_id:
        return {"status": "REJECTED", "reason": "session_id must be text without '#'"}
    shop = _shop()
    if action == "quote":
        memory = shop.quote(session_id, str(event.get("book", "")))
        if memory is None:
            return {"status": "NOT_FOUND"}
        return {"status": "QUOTED", "total": int(memory["total"])}
    if action == "charge":
        return shop.charge(session_id)
    return {"status": "REJECTED", "reason": "action must be quote or charge"}
