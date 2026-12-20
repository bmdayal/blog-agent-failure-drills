# Test report, 20 December 2026 (rerun after review fixes)

- `python -m unittest test_shop`: 16 tests, OK
  - repo virtualenv, Python 3.14.8, boto3 1.44.23, moto 5.2.4
- `agent/`: `python -m unittest test_app`: 11 tests, OK (Python 3.14.8, strands-agents 1.69.0,
  bedrock-agentcore 1.26.1; scripted model, no Bedrock calls)
- Clean copy of the files with a new virtualenv from the pinned requirements files, Python 3.15.0
  (boto3 1.44.23, moto 5.2.4, strands-agents 1.69.0, bedrock-agentcore 1.26.1): 16 and 11 tests, OK
- `cfn-lint template.yaml` (1.57.2): no findings
- `python3 permissions.py` (the Medium drill whose counts the article quotes) rerun: output identical to
  `code/permissions-output.txt`

Not run: AgentCore deployment, a real Bedrock model, Cognito, the Runtime's JWT authorizer, `sam build`,
any AWS deployment, Python 3.13 (the template runtime), IAM or KMS key-policy enforcement (moto does not
enforce them).
