"""Lambda entry points. The tools write the lineage record as they read; the rebuild job refreshes the index."""
import logging
import os
import time

import boto3
from botocore.config import Config

from lineage import POLICY, AlreadyFinished, Lineage, PolicyIndex, Records


def _wire():
    config = Config(connect_timeout=1, read_timeout=3, retries={"total_max_attempts": 2})
    db = boto3.resource("dynamodb", config=config)
    prefix = os.environ.get("TABLE_PREFIX", "")
    records = Records(db.Table(prefix + "records"))
    return records, PolicyIndex(db.Table(prefix + "index"), records), Lineage(db.Table(prefix + "lineage"))


def tools_handler(event, context):
    answer_id, action = event.get("answer_id"), event.get("action")
    if not isinstance(answer_id, str) or not answer_id or "#" in answer_id:
        return {"status": "REJECTED"}
    records, index, lineage = _wire()
    now = time.time()
    try:
        if action == "get_order":
            order_id = str(event.get("order_id", ""))
            order = records.latest(order_id)
            if not order:
                return {"status": "NOT_FOUND"}
            lineage.record_read(answer_id, order_id, int(order["version"]), order.get("subject"),
                                "get_order", {"order_id": order_id}, now)       # first
            return {"status": "OK", "order": order["content"]}                   # then the data
        if action == "search_policy":
            hit = index.search(POLICY)
            lineage.record_read(answer_id, POLICY, int(hit["source_version"]), None,
                                "search_policy", {"query": str(event.get("query", ""))}, now)
            return {"status": "OK", "text": hit["text"]}
        if action == "finish":
            lineage.finish(answer_id, str(event.get("text", "")), now)
            return {"status": "RECORDED"}
    except AlreadyFinished:
        return {"status": "ALREADY_RECORDED"}
    except Exception:
        logging.exception("tool failed: %s", action)
        return {"status": "UNAVAILABLE"}          # no lineage, no data
    return {"status": "REJECTED"}


def index_handler(event, context):
    records, index, _ = _wire()
    index.rebuild(POLICY, time.time())
    return {"status": "REBUILT"}
