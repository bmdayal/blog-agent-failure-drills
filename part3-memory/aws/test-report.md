# Test report, 19 December 2026 (rerun after review fixes)

- Clean copy of the files with a new virtualenv from the pinned requirements files, Python 3.15.0
  (boto3 1.44.23, moto 5.2.4, strands-agents 1.69.0, bedrock-agentcore 1.26.1): `test_shop` 18 tests OK,
  `agent/test_app` 7 tests OK
- `python3 memory.py` (the Medium drill whose numbers the article quotes) rerun: output identical to
  `code/memory-output.txt`

- `python -m unittest test_shop`: 18 tests, OK
  - repo virtualenv, Python 3.14.8, boto3 1.44.23, moto 5.2.4
- `agent/`: `python -m unittest test_app`: 7 tests, OK (Python 3.14.8, strands-agents 1.69.0,
  bedrock-agentcore 1.26.1, boto3 1.44.23; scripted model, no Bedrock calls)
- `cfn-lint template.yaml` (1.57.2): no findings

Not run: AgentCore deployment, a real Bedrock model, `sam build`, any AWS deployment, Python 3.13
(the template runtime), real concurrency or
real DynamoDB transaction conflicts (moto is an emulator).
