# Test report, 28 December 2026 (conflict retry added after a reader comment)

- Added a jittered retry for `TransactionConflict`-only cancellations (`Shop._run`) and six tests (`ConflictTests`). `test_shop`: 24 tests OK, `agent/test_app`: 7 tests OK, run in the repo virtualenv (Python 3.14.8, boto3 1.44.23, moto 5.2.4). With `tries=1` (retry off), 5 of the 6 new tests fail, so they do exercise the retry; the sixth, which checks other cancellations are not retried, passes either way.
- The conflict error is injected: moto cannot produce a real transaction conflict, and nothing was run against real DynamoDB. The clean-install run below was made before this change and has not been repeated.

## Earlier run, 19 December 2026 (rerun after review fixes)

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
