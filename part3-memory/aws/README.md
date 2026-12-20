# Drill 3 on AWS: stop an agent charging a price it only remembers

An agent quotes a total and saves it. Before charging, one DynamoDB transaction
checks that every record the total came from still has the version the agent saw.

- `agent/`: Strands agent for AgentCore Runtime, with its own requirements and tests
- `shop.py`: the records, the quote (the agent's memory) and the charge transaction
- `handler.py`: Lambda entry point for the quote and charge tools
- `test_shop.py`: change a record between quote and charge, with moto
- `template.yaml`: one function and one table

## Test (no AWS account needed)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m unittest test_shop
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
```

Clean up with `sam delete`.

## Limits

One open quote per session: a new quote replaces the old one. The tests run on
moto, an emulator, so they say nothing about real DynamoDB transaction conflicts,
throttling or cost. Python 3.13, the template runtime, is untested. No
authentication beyond IAM, and no alarms. The agent keeps its conversation in
process memory, which is not enough once you run more than one copy.
