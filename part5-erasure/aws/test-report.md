# Test report, 20 December 2026

- `python -m unittest test_erasure`: 19 tests, OK
  - repo virtualenv, Python 3.14.8, boto3 1.44.23, moto 5.2.4
  - the paging test was checked to fail when paging is removed from the code
- `agent/`: `python -m unittest test_app`: 5 tests, OK (Python 3.14.8, strands-agents 1.69.0,
  bedrock-agentcore 1.26.1; scripted model, no Bedrock calls)
- Clean copy of the files with a new virtualenv from the pinned requirements files, Python 3.15.0
  (boto3 1.44.23, moto 5.2.4, strands-agents 1.69.0, bedrock-agentcore 1.26.1): 19 and 5 tests, OK
- `cfn-lint template.yaml` (1.57.2): no findings
- `python3 erasure.py` (the Medium drill whose results the article quotes) rerun: output identical to
  `code/erasure-output.txt`

AgentCore Memory is a fake. Every call it receives is validated against the request shape in boto3's service
model for `bedrock-agentcore` (parameter names, required fields, length limits), which is how an ID that was too
short was caught. That checks the shape of the calls, not the service's behaviour.

Not run: AgentCore deployment or a real memory store, a real Bedrock model or knowledge base, `sam build`,
any AWS deployment, Python 3.13 (the template runtime), DynamoDB Streams, CloudWatch Logs, AWS Backup, real
S3 versioning and DynamoDB backups (moto emulates them).
