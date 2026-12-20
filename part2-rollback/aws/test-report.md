# Test report, 13 December 2026

- `python -m unittest test_workflow`: 16 tests, OK
  - repo virtualenv, Python 3.14.8, boto3 1.43.114, moto 5.2.4
  - clean copy of the .py files with a second virtualenv, Python 3.15.0: 16 tests, OK
- `cfn-lint template.yaml` (1.57.2): no findings

- `agent/`: `python -m unittest test_app`: 6 tests, OK (Python 3.14.8, strands-agents 1.69.0,
  bedrock-agentcore 1.26.1, boto3 1.44.23; scripted model, no Bedrock calls)
- Local HTTP check of the AgentCore app's `/invocations` with a missing change_id: 200, error returned

Not run: AgentCore deployment, a real Bedrock model, `sam build`, any AWS deployment, Python 3.13 (the template runtime),
real concurrency (moto is an emulator).

Rerun 20 December 2026 from a fresh clone of the public repository, Python 3.15.0, boto3 1.44.23, moto 5.2.4 (the versions now pinned in requirements-dev.txt): all tests above pass. The runs listed above used boto3 1.43.114.
