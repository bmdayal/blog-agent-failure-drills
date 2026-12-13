"""The caller's side: one key per intended refund, reused on every retry."""
import json
import random
import time
import uuid

import boto3
from botocore.config import Config
from botocore.exceptions import (ConnectionClosedError, ConnectTimeoutError,
                                 EndpointConnectionError, ReadTimeoutError)

# boto3 network errors are not subclasses of Python's TimeoutError.
NO_REPLY = (ConnectionClosedError, ConnectTimeoutError,
            EndpointConnectionError, ReadTimeoutError)


def new_refund(order_id, amount_cents):
    """Call once when the refund is approved, then SAVE the result before sending."""
    return {"op_key": str(uuid.uuid4()), "order_id": order_id,
            "amount_cents": amount_cents}


def lambda_tool(function_name, client=None):
    """Turn the Lambda function into a call_tool for send()."""
    client = client or boto3.client("lambda", config=Config(
        read_timeout=15,                      # longer than the function timeout
        retries={"total_max_attempts": 1}))   # send() does the retrying

    def call_tool(request):
        try:
            response = client.invoke(FunctionName=function_name,
                                     Payload=json.dumps(request))
        except NO_REPLY:
            return {"status": "UNKNOWN"}
        if "FunctionError" in response:       # the function raised or timed out
            return {"status": "UNKNOWN"}
        return json.load(response["Payload"])

    return call_tool


def send(call_tool, request, attempts=4, base_delay=0.5):
    for attempt in range(attempts):
        try:
            reply = call_tool(request)        # the same op_key every time
            if reply["status"] != "UNKNOWN":
                return reply
        except TimeoutError:
            pass                              # no reply: the outcome is unknown
        if attempt < attempts - 1:
            time.sleep(random.uniform(0, base_delay * 2 ** attempt))
    return {"status": "UNKNOWN", "op_key": request["op_key"]}  # reconcile later
