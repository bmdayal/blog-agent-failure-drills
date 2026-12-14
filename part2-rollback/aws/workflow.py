"""Run a four-step order change. Undo it if a step cannot be confirmed."""
import logging
import os
import random
import time

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from journal import OPEN, Journal
from services import FINAL, Services

STEPS = ("hold", "charge", "label", "email")
ATTEMPTS = 3


def call(fn, order_id, step, sleep=time.sleep):
    """Retry with the same ID. None means the outcome is unknown."""
    for attempt in range(ATTEMPTS):
        try:
            return fn(order_id, step)
        except (BotoCoreError, ClientError):   # timeouts, throttling, 5xx
            if attempt < ATTEMPTS - 1:
                sleep(random.uniform(0, 0.1 * 2 ** attempt))
    return None


def run_order(order_id, services, journal):
    if not journal.start(order_id):            # a repeated request changes nothing
        return journal.read(order_id)["state"]
    for step in STEPS:
        if not journal.intend(order_id, step):  # recovery has taken over
            return journal.read(order_id)["state"]
        if call(services.do, order_id, step) != "done":
            return roll_back(order_id, services, journal)
    journal.move(order_id, "COMPLETED", ("RUNNING",))
    return "COMPLETED"


def roll_back(order_id, services, journal):
    """Close every intended step, newest first."""
    if not journal.move(order_id, "ROLLING_BACK", OPEN):
        return journal.read(order_id)["state"]
    intended = journal.read(order_id).get("steps", set())
    state = "ROLLED_BACK"
    for step in reversed([s for s in STEPS if s in intended]):
        result = call(services.close, order_id, step)
        if step == FINAL and result == "done":
            state = "COMPLETED"                # past the point of no return
            break
        if result is None:
            state = "REVIEW"                   # a person has to look
            if step == FINAL:
                break                          # email unknown: undo nothing
    journal.move(order_id, state, ("ROLLING_BACK",))
    return state


def recover(services, journal, stale_after):
    cutoff = int(time.time()) - stale_after
    results = {}
    for order_id in list(journal.stale(cutoff)):
        try:
            results[order_id] = roll_back(order_id, services, journal)
        except (BotoCoreError, ClientError):   # one bad order must not stop the rest
            logging.exception("recovery failed for %s; next run retries", order_id)
            results[order_id] = "ERROR"
    return results


def _wire():
    # One attempt per call, so call() is the only place that retries.
    db = boto3.resource("dynamodb", config=Config(
        connect_timeout=1, read_timeout=2, retries={"total_max_attempts": 1}))
    return (Services(db.Table(os.environ["SERVICES_TABLE"])),
            Journal(db.Table(os.environ["JOURNAL_TABLE"])))


def order_handler(event, context):
    order_id = event.get("order_id")
    if not isinstance(order_id, str) or not order_id or "#" in order_id:
        return {"status": "REJECTED", "reason": "order_id must be text without '#'"}
    return {"status": run_order(order_id, *_wire())}


def recovery_handler(event, context):
    return recover(*_wire(), stale_after=int(os.environ["STALE_AFTER_SECONDS"]))
