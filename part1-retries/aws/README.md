# Refund tool: idempotent agent tool calls on AWS

An AI agent retries a refund without paying twice. One key per refund, a
conditional write in Amazon DynamoDB, and the same key sent to the payment
provider. All data is fictional.

## Prerequisites

- Python 3 (tested with the version in test-report.md)
- No AWS account for the tests
- To deploy: an AWS account, the AWS SAM CLI, and permission to invoke the function

## Set up and test

    python3 -m venv .venv
    source .venv/bin/activate
    pip install -r requirements-dev.txt
    python -m unittest -v test_refund_tool

Expected: six tests, `OK`.

## Deploy (not tested by the author)

    sam build
    sam deploy --guided

Then call it, using the `FunctionName` output:

    from agent_client import lambda_tool, new_refund, send
    request = new_refund("ORDER-1", 2500)   # save this before sending
    print(send(lambda_tool("<FunctionName>"), request))

## Clean up

    sam delete

This removes the function and the table, including its records. Lambda and
DynamoDB can incur charges while deployed.

## Limits

- `payments.py` is an in-memory stand-in. Replace it with a provider that
  accepts idempotency keys.
- No approval or order-total check. Provider declines and other errors are not
  handled.
- The tests use moto and a stub Lambda client, not AWS.
