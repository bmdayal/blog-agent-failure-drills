# Test report: code/aws

Run 12 December 2026 in a new virtual environment built from requirements-dev.txt.
Python 3.15.0, boto3 1.43.114, moto 5.2.4, macOS. `cfn-lint` 1.57.2 on template.yaml: clean.

These are local tests against an emulator and a stub. Nothing was deployed or
run on AWS, `sam build` was not run, and Python 3.13 (the Lambda runtime in the
template) was not tested.

```
test_agent_retries_after_a_lost_tool_reply (test_refund_tool.RefundToolTests.test_agent_retries_after_a_lost_tool_reply) ... ok
test_bad_amounts_are_rejected_before_any_write (test_refund_tool.RefundToolTests.test_bad_amounts_are_rejected_before_any_write) ... ok
test_boto3_timeout_and_function_error_are_retried (test_refund_tool.RefundToolTests.test_boto3_timeout_and_function_error_are_retried) ... ok
test_lost_provider_reply_stays_pending_then_completes (test_refund_tool.RefundToolTests.test_lost_provider_reply_stays_pending_then_completes) ... ok
test_repeat_pays_once (test_refund_tool.RefundToolTests.test_repeat_pays_once) ... ok
test_same_key_with_other_amount_is_rejected (test_refund_tool.RefundToolTests.test_same_key_with_other_amount_is_rejected) ... ok

----------------------------------------------------------------------
Ran 6 tests in 0.584s

OK
```

Rerun 20 December 2026 from a fresh clone of the public repository, Python 3.15.0, boto3 1.44.23, moto 5.2.4 (the versions now pinned in requirements-dev.txt): all tests above pass. The runs listed above used boto3 1.43.114.
