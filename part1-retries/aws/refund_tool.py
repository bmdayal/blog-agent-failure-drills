"""Refund tool for an AI agent: AWS Lambda + Amazon DynamoDB. All data is fictional."""
import os

import boto3
from botocore.exceptions import ClientError

import payments


def reserve(table, op_key, order_id, amount_cents):
    """Record the intent before any money moves. Returns the saved item."""
    item = {"op_key": op_key, "order_id": order_id,
            "amount_cents": amount_cents, "status": "PENDING"}
    try:
        table.put_item(Item=item,
                       ConditionExpression="attribute_not_exists(op_key)")
        return item
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        return table.get_item(Key={"op_key": op_key}, ConsistentRead=True)["Item"]


def invalid(event):
    """Return why the request is unusable, or None."""
    for name in ("op_key", "order_id"):
        if not isinstance(event.get(name), str) or not event[name]:
            return f"{name} must be a non-empty string"
    amount = event.get("amount_cents")
    if type(amount) is not int or amount <= 0:   # also rejects floats and True
        return "amount_cents must be a positive whole number"
    return None


def process(table, provider, event):
    reason = invalid(event)
    if reason:
        return {"status": "REJECTED", "reason": reason}
    op_key, order_id = event["op_key"], event["order_id"]
    amount_cents = event["amount_cents"]
    saved = reserve(table, op_key, order_id, amount_cents)

    if (saved["order_id"], saved["amount_cents"]) != (order_id, amount_cents):
        return {"status": "REJECTED", "reason": "key reused for a different refund"}
    if saved["status"] == "DONE":
        return {"status": "DONE", "refund_id": saved["refund_id"]}

    # New, or PENDING after an earlier attempt: the provider gets the same key.
    try:
        refund_id = provider.refund(order_id, amount_cents,
                                    idempotency_key=op_key)
    except TimeoutError:
        return {"status": "UNKNOWN"}  # the record stays PENDING

    table.update_item(
        Key={"op_key": op_key},
        UpdateExpression="SET #s = :done, refund_id = :r",
        ExpressionAttributeNames={"#s": "status"},  # status is a reserved word
        ExpressionAttributeValues={":done": "DONE", ":r": refund_id},
    )
    return {"status": "DONE", "refund_id": refund_id}


def lambda_handler(event, context):
    table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    return process(table, payments.client(), event)
