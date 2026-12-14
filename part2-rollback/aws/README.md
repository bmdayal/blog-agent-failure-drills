# Drill 2 on AWS: undo a task that fails halfway

A Lambda workflow runs hold, charge, courier label and email. It writes each
intent to a DynamoDB journal, and each service can close a step's ID.

- `agent/`: Strands agent for AgentCore Runtime, with its own requirements and tests
- `services.py`: `do` and `close` on one item per order and step
- `journal.py`: intended steps and order state, with conditional updates
- `workflow.py`: run, retry, roll back, recover; Lambda handlers
- `test_workflow.py`: failure injection with moto
- `template.yaml`: two functions, two tables, a one-minute schedule

## Test (no AWS account needed)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m unittest test_workflow
```

## Test the agent (no model calls)

```bash
cd agent && pip install -r requirements.txt && python -m unittest test_app
```

Not deployed to AgentCore or run against a Bedrock model.

## Deploy (optional, may incur charges)

Not run by the author of this example.

```bash
sam build && sam deploy --guided
sam remote invoke OrderWorkflow --stack-name <your-stack> --event '{"order_id": "ORDER-1"}'
```

Clean up with `sam delete`. The recovery schedule runs every minute until you do.

## Limits

`order_id` identifies one change, not the whole order. Once it is used, even by
a change that rolled back, it cannot run again; a new attempt needs a new ID.
Journal writes are not retried. Python 3.13, the template runtime, is untested.

One table stands in for four services, and the undo is a marker, not a real
refund or stock change. No authentication beyond IAM, no alarms, no review
queue. Recovery scans the table.
