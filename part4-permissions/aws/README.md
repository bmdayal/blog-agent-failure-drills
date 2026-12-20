# Drill 4 on AWS: give each task its own signed token

A support agent reads orders through tools. The application mints a token for one task,
signed with an AWS KMS HMAC key. Each tool verifies the token, checks the person's rights
and the task's limits, and logs who asked.

- `agent/`: Strands agent for AgentCore Runtime, with its own requirements and tests
- `access.py`: mint (`kms:GenerateMac`) and verify (`kms:VerifyMac`) a task token
- `shop.py`: the tools, the rights check and the audit log
- `handler.py`: Lambda entry point for the three tools
- `test_shop.py`: the six requests of the drill, token attacks and the audit log, with moto
- `template.yaml`: one HMAC key, one table, one function that can only verify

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

The agent test imports `access.py` from this folder. When you deploy the agent, copy `access.py`
next to `app.py`. Not deployed to AgentCore or run against a Bedrock model.

## Deploy (optional, may incur charges)

Not run by the author of this example.

```bash
sam build && sam deploy --guided
```

Clean up with `sam delete`. You also need a Cognito user pool (or another OpenID Connect provider),
the Runtime's JWT authorizer, the `Authorization` request header allowlisted, `kms:GenerateMac` for
the runtime role and `lambda:InvokeFunction` on the tool function. None of that is in the template.

## Limits

The tests run on moto, an emulator that does not enforce IAM or KMS key policies, so the split between
the role that mints and the role that verifies is untested. The agent reads the caller's claims without
re-checking the signature, which is only safe behind the Runtime's authorizer. The staff group claim name
(`cognito:groups`) is an assumption. Search scans the table. Python 3.13, the template runtime, is untested.
