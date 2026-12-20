"""Run the drill's story on DynamoDB: a policy that changes, a weekly index, an erasure.
Uses moto, a local AWS emulator."""
import json
import unittest

import boto3
from boto3.dynamodb.conditions import Key
from moto import mock_aws

import handler
from lineage import POLICY, AlreadyFinished, Lineage, PolicyIndex, Records

DAY = 86400
V1 = "Physical items may be returned within 30 days. Digital items cannot be returned."
V2 = "Items may be returned within 30 days."                    # published by mistake
V3 = V1


def make_tables():
    db = boto3.resource("dynamodb", region_name="us-east-1")
    for name, keys in (("records", ("pk", "sk")), ("index", ("pk",)), ("lineage", ("pk", "sk"))):
        db.create_table(TableName=name, BillingMode="PAY_PER_REQUEST",
                        KeySchema=[{"AttributeName": k, "KeyType": t} for k, t in zip(keys, ("HASH", "RANGE"))],
                        AttributeDefinitions=[{"AttributeName": k, "AttributeType": "S"} for k in keys])
    records = Records(db.Table("records"))
    return records, PolicyIndex(db.Table("index"), records), Lineage(db.Table("lineage"))


def answer_refund(records, index, lineage, answer_id, order_id, at):
    """What the tools do for one refund question: read the order, search the policy, answer."""
    order = records.as_of(order_id, at)
    lineage.record_read(answer_id, order_id, int(order["version"]), order.get("subject"),
                        "get_order", {"order_id": order_id}, at)
    hit = index.search(POLICY)
    lineage.record_read(answer_id, POLICY, int(hit["source_version"]), None, "search_policy", {}, at)
    text = "No, cannot be returned." if "cannot" in hit["text"] else "Yes, can be returned."
    lineage.finish(answer_id, text, at)


@mock_aws
class LineageTests(unittest.TestCase):
    def setUp(self):
        self.records, self.index, self.lineage = make_tables()
        for version, day, text in ((1, 0, V1), (2, 10, V2), (3, 20, V3)):
            self.records.put(POLICY, {"text": text}, at=day * DAY)
        self.records.put("O1", {"item": "digital", "status": "placed"}, subject="C1", at=0)
        self.records.put("O2", {"item": "digital", "status": "placed"}, subject="C2", at=0)

    def at_day(self, answer_id, order_id, day):
        # the index was last rebuilt on a multiple of 7 days
        self.index.rebuild(POLICY, int(day // 7) * 7 * DAY + 1)
        answer_refund(self.records, self.index, self.lineage, answer_id, order_id, day * DAY)

    def test_the_index_is_a_week_behind_the_live_policy(self):
        self.at_day("a70", "O1", 10.26)             # v2 is live, the index still holds v1
        self.at_day("a380", "O1", 20.36)            # v3 is live, the index still holds v2
        self.assertEqual(self.lineage.reads_of("a70")[1], (POLICY, 1, None))
        self.assertEqual(self.lineage.reads_of("a380")[1], (POLICY, 2, None))
        self.assertEqual(self.records.as_of(POLICY, 10.26 * DAY)["version"], 2)   # what a timestamp would say
        self.assertEqual(self.records.as_of(POLICY, 20.36 * DAY)["version"], 3)

    def test_the_audit_for_the_bad_policy_finds_what_was_read_not_what_was_live(self):
        for answer_id, day in (("a5", 5), ("a12", 12), ("a16", 16), ("a20", 20.4), ("a22", 22)):
            self.at_day(answer_id, "O1", day)
        # index: v1 until day 14, v2 from day 14 to 21, v3 after day 21
        self.assertEqual(self.lineage.answers_using(POLICY, 2), ["a16", "a20"])
        live_v2 = [a for a, d in (("a5", 5), ("a12", 12), ("a16", 16), ("a20", 20.4), ("a22", 22)) if 10 <= d < 20]
        self.assertNotEqual(live_v2, self.lineage.answers_using(POLICY, 2))      # a timestamp audit is wrong

    def test_each_answer_lists_every_record_and_version_it_read(self):
        self.at_day("a1", "O1", 3)
        self.assertEqual(self.lineage.reads_of("a1"), [("O1", 1, "C1"), (POLICY, 1, None)])

    def test_the_audit_still_works_after_the_customer_is_erased(self):
        self.at_day("a1", "O1", 3)
        self.at_day("a2", "O2", 3)
        self.records.forget_subject("C1")
        self.assertIsNone(self.records.latest("O1"))                             # the tables cannot say who owned it
        self.assertEqual(self.lineage.answers_about("C1"), ["a1"])
        self.assertEqual(self.lineage.answers_about("C2"), ["a2"])

    def test_redacting_blanks_the_text_and_arguments_and_keeps_what_was_read(self):
        self.at_day("a1", "O1", 3)
        self.lineage.record_read("a2", POLICY, 1, "C1", "search_policy", {"query": "Ana Lopez returns"}, 4)   # never finished
        self.lineage.redact("C1")
        item = self.lineage.table.get_item(Key={"pk": "answer#a1", "sk": "answer"})["Item"]
        self.assertEqual(item["text"], "[erased]")
        self.assertEqual(self.lineage.reads_of("a1")[0], ("O1", 1, "C1"))
        for answer_id in ("a1", "a2"):
            reads = [i for i in self.lineage.table.query(
                KeyConditionExpression=Key("pk").eq(f"answer#{answer_id}"))["Items"] if i["sk"].startswith("read#")]
            self.assertTrue(all(r["args"] == {} for r in reads))
        self.assertEqual(self.lineage.reads_of("a2"), [(POLICY, 1, "C1")])

    def test_an_answer_cannot_be_written_twice(self):
        self.at_day("a1", "O1", 3)
        with self.assertRaises(AlreadyFinished):
            self.lineage.finish("a1", "A different answer.", 5)
        self.assertEqual(self.lineage.table.get_item(Key={"pk": "answer#a1", "sk": "answer"})["Item"]["text"],
                         "No, cannot be returned.")

    def test_an_answer_that_never_finished_is_still_audited(self):
        order = self.records.latest("O1")
        self.lineage.record_read("a9", "O1", int(order["version"]), "C1", "get_order", {}, 5)
        self.assertEqual(self.lineage.answers_about("C1"), ["a9"])

    def test_reading_the_same_record_twice_in_one_answer_is_recorded_twice(self):
        for _ in range(2):
            self.lineage.record_read("a1", "O1", 1, "C1", "get_order", {}, 5)
        self.assertEqual(len(self.lineage.reads_of("a1")), 2)
        self.assertEqual(self.lineage.answers_about("C1"), ["a1"])

    def test_a_record_keeps_its_old_versions(self):
        self.records.put("O1", {"item": "digital", "status": "shipped"}, subject="C1", at=5 * DAY)
        self.assertEqual(self.records.as_of("O1", 3 * DAY)["content"]["status"], "placed")
        self.assertEqual(self.records.as_of("O1", 6 * DAY)["content"]["status"], "shipped")
        self.assertEqual(self.records.latest("O1")["version"], 2)


@mock_aws
class HandlerTests(unittest.TestCase):
    def setUp(self):
        import os
        self.records, self.index, self.lineage = make_tables()
        self.records.put(POLICY, {"text": V1}, at=0)
        self.records.put("O1", {"item": "digital"}, subject="C1", at=0)
        self.index.rebuild(POLICY, 1)
        os.environ.update(TABLE_PREFIX="", AWS_DEFAULT_REGION="us-east-1")

    def call(self, **event):
        return handler.tools_handler(event, None)

    def test_the_tools_write_the_read_before_returning_the_data(self):
        self.assertEqual(self.call(action="get_order", answer_id="A1", order_id="O1")["order"], {"item": "digital"})
        self.assertEqual(self.call(action="search_policy", answer_id="A1")["text"], V1)
        self.assertEqual(self.call(action="finish", answer_id="A1", text="No."), {"status": "RECORDED"})
        self.assertEqual(self.lineage.reads_of("A1"), [("O1", 1, "C1"), (POLICY, 1, None)])

    def test_if_the_lineage_cannot_be_written_the_agent_gets_no_data(self):
        self.lineage.table.meta.client.delete_table(TableName="lineage")
        with self.assertLogs(level="ERROR"):
            result = self.call(action="get_order", answer_id="A1", order_id="O1")
        self.assertEqual(result, {"status": "UNAVAILABLE"})
        self.assertNotIn("order", result)

    def test_a_second_finish_for_the_same_answer_is_refused(self):
        self.call(action="finish", answer_id="A1", text="First.")
        self.assertEqual(self.call(action="finish", answer_id="A1", text="Second."), {"status": "ALREADY_RECORDED"})
        item = self.lineage.table.get_item(Key={"pk": "answer#A1", "sk": "answer"})["Item"]
        self.assertEqual(item["text"], "First.")

    def test_bad_input_is_rejected(self):
        for event in ({"action": "get_order"}, {"action": "get_order", "answer_id": "a#b"},
                      {"action": "delete_everything", "answer_id": "A1"}):
            self.assertEqual(self.call(**event), {"status": "REJECTED"})

    def test_a_missing_order_is_not_found_and_writes_nothing(self):
        self.assertEqual(self.call(action="get_order", answer_id="A1", order_id="NOPE"), {"status": "NOT_FOUND"})
        self.assertEqual(self.lineage.reads_of("A1"), [])

    def test_the_index_job_rebuilds_from_the_latest_version(self):
        self.records.put(POLICY, {"text": V2}, at=5)
        handler.index_handler({}, None)
        self.assertEqual(self.index.search(POLICY)["source_version"], 2)


if __name__ == "__main__":
    unittest.main()
