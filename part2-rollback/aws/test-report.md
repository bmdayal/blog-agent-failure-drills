# Test report, 13 December 2026

- `python -m unittest test_workflow`: 16 tests, OK
  - repo virtualenv, Python 3.14.8, boto3 1.43.114, moto 5.2.4
  - clean copy of the .py files with a second virtualenv, Python 3.15.0: 16 tests, OK
- `cfn-lint template.yaml` (1.57.2): no findings

Not run: `sam build`, any AWS deployment, Python 3.13 (the template runtime),
real concurrency (moto is an emulator).
