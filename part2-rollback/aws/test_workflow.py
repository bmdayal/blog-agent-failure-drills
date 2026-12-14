"""Break each step on purpose. Uses moto, a local AWS emulator."""
import os
import unittest
from unittest import mock

import boto3
from botocore.exceptions import ReadTimeoutError
from moto import mock_aws

import workflow as wf
from journal import Journal
from services import Services


def timeout():
    return ReadTimeoutError(endpoint_url="https://service.invalid")


class Crash(Exception):
    """Stands in for the workflow process dying."""


class Faulty(Services):
    """Real service logic, with one failure injected on one call."""

    def __init__(self, table, fault=None, action="do", step="label", times=99):
        super().__init__(table)
        self.fault, self.where, self.times = fault, (action, step), times
        self.late = []

    def _inject(self, action, order_id, step, apply):
        if (action, step) != self.where or not self.fault or self.times == 0:
            return apply(order_id, step)
        self.times -= 1
        if self.fault == "lost_reply":          # it happened, the answer did not
            apply(order_id, step)
        if self.fault == "slow":                # it will happen later
            self.late.append((apply, order_id, step))
        if self.fault == "crash_after":
            apply(order_id, step)
            raise Crash
        raise timeout()

    def do(self, order_id, step):
        return self._inject("do", order_id, step, super().do)

    def close(self, order_id, step):
        return self._inject("close", order_id, step, super().close)

    def deliver_late(self):
        return [apply(order_id, step) for apply, order_id, step in self.late]


@mock_aws
class WorkflowTests(unittest.TestCase):
    def setUp(self):
        db = boto3.resource("dynamodb", region_name="us-east-1")
        make = lambda name, key: db.create_table(
            TableName=name, BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": key, "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": key, "AttributeType": "S"}])
        self.table = make("services", "pk")
        self.journal = Journal(make("journal", "order_id"))

    def run_with(self, **fault):
        services = Faulty(self.table, **fault)
        state = wf.run_order("ORDER-1", services, self.journal)
        services.deliver_late()
        left = [s for s in wf.STEPS if services.active("ORDER-1", s)]
        return state, left

    def test_no_failure(self):
        self.assertEqual(self.run_with(), ("COMPLETED", list(wf.STEPS)))

    def test_one_lost_reply_is_absorbed_by_a_retry(self):
        self.assertEqual(self.run_with(fault="lost_reply", times=1),
                         ("COMPLETED", list(wf.STEPS)))

    def test_courier_lost_request(self):
        self.assertEqual(self.run_with(fault="lost_request"), ("ROLLED_BACK", []))

    def test_courier_reply_always_lost(self):
        self.assertEqual(self.run_with(fault="lost_reply"), ("ROLLED_BACK", []))

    def test_slow_request_arrives_after_rollback(self):
        self.assertEqual(self.run_with(fault="slow"), ("ROLLED_BACK", []))

    def test_late_request_is_refused(self):
        services = Services(self.table)
        self.assertEqual(services.close("ORDER-1", "label"), "undone")
        self.assertEqual(services.do("ORDER-1", "label"), "refused")
        self.assertFalse(services.active("ORDER-1", "label"))

    def test_charge_keeps_its_history_and_close_is_repeatable(self):
        services = Services(self.table)
        services.do("ORDER-1", "charge")
        services.close("ORDER-1", "charge")
        first = services._item("ORDER-1", "charge")
        services.close("ORDER-1", "charge")
        self.assertEqual(services._item("ORDER-1", "charge"), first)
        self.assertIn("done_at", first)
        self.assertIn("closed_at", first)

    def test_sent_email_keeps_the_order(self):
        self.assertEqual(self.run_with(fault="lost_reply", step="email"),
                         ("COMPLETED", list(wf.STEPS)))

    def test_unsent_slow_email_is_blocked(self):
        self.assertEqual(self.run_with(fault="slow", step="email"),
                         ("ROLLED_BACK", []))

    def test_undo_that_cannot_be_confirmed_goes_to_review(self):
        services = Faulty(self.table, fault="lost_request", action="close",
                          step="charge")
        services.do("ORDER-1", "charge")
        self.journal.start("ORDER-1")
        self.journal.intend("ORDER-1", "charge")
        self.assertEqual(wf.roll_back("ORDER-1", services, self.journal), "REVIEW")

    def test_unknown_email_undoes_nothing(self):
        services = Faulty(self.table, fault="lost_request", action="close",
                          step="email")
        self.journal.start("ORDER-1")
        for step in wf.STEPS:
            self.journal.intend("ORDER-1", step)
            if step != "email":
                services.do("ORDER-1", step)
        self.assertEqual(wf.roll_back("ORDER-1", services, self.journal), "REVIEW")
        self.assertTrue(services.active("ORDER-1", "charge"))

    def test_recovery_after_a_crash(self):
        with self.assertRaises(Crash):
            self.run_with(fault="crash_after")
        services = Services(self.table)
        self.assertEqual(self.journal.read("ORDER-1")["state"], "RUNNING")
        self.assertEqual(wf.recover(services, self.journal, stale_after=60), {})
        self.assertEqual(wf.recover(services, self.journal, stale_after=-1),
                         {"ORDER-1": "ROLLED_BACK"})
        self.assertFalse(any(services.active("ORDER-1", s) for s in wf.STEPS))

    def test_one_failing_order_does_not_stop_recovery(self):
        for order_id in ("A", "B", "C"):
            self.journal.start(order_id)
        move = self.journal.move

        def flaky(order_id, new, expected):
            if order_id == "A":
                raise timeout()
            return move(order_id, new, expected)

        with mock.patch.object(self.journal, "move", flaky), self.assertLogs():
            results = wf.recover(Services(self.table), self.journal, stale_after=-1)
        self.assertEqual(results, {"A": "ERROR", "B": "ROLLED_BACK",
                                   "C": "ROLLED_BACK"})

    def test_lambda_handlers(self):
        env = {"SERVICES_TABLE": "services", "JOURNAL_TABLE": "journal",
               "STALE_AFTER_SECONDS": "60", "AWS_DEFAULT_REGION": "us-east-1"}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(wf.order_handler({"order_id": "H-1"}, None),
                             {"status": "COMPLETED"})
            self.assertEqual(wf.order_handler({"order_id": "a#b"}, None)["status"],
                             "REJECTED")
            self.assertEqual(wf.recovery_handler({}, None), {})

    def test_old_worker_cannot_continue_after_recovery_starts(self):
        self.journal.start("ORDER-1")
        self.journal.move("ORDER-1", "ROLLING_BACK", ("RUNNING",))
        self.assertFalse(self.journal.intend("ORDER-1", "charge"))

    def test_repeated_request_changes_nothing(self):
        self.run_with()
        self.assertEqual(self.run_with(), ("COMPLETED", list(wf.STEPS)))


if __name__ == "__main__":
    unittest.main()
