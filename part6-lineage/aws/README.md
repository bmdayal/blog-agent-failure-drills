# Drill 6 on AWS: trace any answer to the data version it read

The tool function writes each read (source ID, version, subject) to a DynamoDB lineage table in one
transaction, before it returns the data to the agent. Audits are queries: what did this answer read, which
answers read this version, which answers touched this person.

- `agent/`: Strands agent for AgentCore Runtime; the application makes the answer ID and records the final answer
- `lineage.py`: versioned records, the index that remembers its source version, the lineage writer and the audit queries
- `handler.py`: Lambda entry points for the tools and the weekly index rebuild
- `test_lineage.py`: the drill's story (policy v1 to v3, weekly index, an erasure) on moto
- `template.yaml`: three tables, a tool function that can only `PutItem` into the lineage table, a weekly rebuild

## Test (no AWS account needed)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m unittest test_lineage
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

Clean up with `sam delete`. Check on a real deployment that a transactional write needs no more than
`dynamodb:PutItem`; moto does not enforce IAM.

## Limits

The index is a DynamoDB table standing in for a search index. A lookup key such as `src#<source>#<version>` collects
every answer that read that version, so a popular source concentrates writes on one partition key; untested at volume.
`redact` and `forget_subject` are admin helpers, not deployed. Python 3.13, the template runtime, is untested.
