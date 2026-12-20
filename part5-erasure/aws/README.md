# Drill 5 on AWS: erase a customer from every copy

Every copy of a customer's data (cached answers, a summary, knowledge documents, chat transcripts,
AgentCore Memory records and events) registers itself under the customer's ID. Erasing walks that
registry, deletes every S3 version, rebuilds multi-customer copies and writes a tombstone.

- `agent/`: Strands agent for AgentCore Runtime. Its only tool asks; it cannot erase
- `erasure.py`: the registry, `erase`, the check (`holders`), the nightly sync and the restore
- `handler.py`: two Lambda entry points, `ask_handler` and `erase_handler`
- `test_erasure.py`: DynamoDB and S3 on moto, AgentCore Memory through a fake checked against boto3's request shapes
- `template.yaml`: four tables, a versioned bucket, two functions

## Test (no AWS account needed)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m unittest test_erasure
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

Empty the bucket (all versions and delete markers) and run `sam delete`. The template takes optional
`MemoryId`, `KnowledgeBaseId` and `DataSourceId` parameters but does not grant the permissions for
AgentCore Memory or `StartIngestionJob`; add them yourself after checking the action names.

## Limits

moto is an emulator, and AgentCore Memory is a fake, so S3 versioning, DynamoDB backups and memory deletes
were tested against assumptions about the services. The namespace listing (`namespacePath`) is read from the
documentation and not run. Backups, DynamoDB Streams, CloudWatch Logs and a real knowledge base are not tested.
The marker check finds only the markers you give it. The erase function is one Lambda with a 60-second timeout.
Python 3.13, the template runtime, is untested.
