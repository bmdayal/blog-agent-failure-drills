# Test report, 20 December 2026

- `python -m unittest test_lineage`: 15 tests, OK
  - repo virtualenv, Python 3.14.8, boto3 1.44.23, moto 5.2.4
- `agent/`: `python -m unittest test_app`: 6 tests, OK (Python 3.14.8, strands-agents 1.69.0,
  bedrock-agentcore 1.26.1; scripted model, no Bedrock calls)
- Clean copy of the files with a new virtualenv from the pinned requirements files, Python 3.15.0
  (boto3 1.44.23, moto 5.2.4, strands-agents 1.69.0, bedrock-agentcore 1.26.1): 15 and 6 tests, OK
- `cfn-lint template.yaml` (1.57.2): no findings
- `python3 lineage.py` (the Medium drill whose scorecard the article quotes) rerun: output identical to
  `code/lineage-output.txt`

Not run: AgentCore deployment, a real Bedrock model or knowledge base, S3 Object Lock, `sam build`, any AWS
deployment, Python 3.13 (the template runtime), IAM enforcement (moto does not enforce it), volume or hot-partition behaviour.
