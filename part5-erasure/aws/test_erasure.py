"""Erase Ana from every store. Uses moto for DynamoDB and S3, and a fake for AgentCore Memory
whose every call is checked against the real API's request shape."""
import unittest

import boto3
import botocore.session
from boto3.dynamodb.conditions import Key
from botocore.validate import validate_parameters
from moto import mock_aws

from erasure import World

MARKERS = ("Ana Lopez", "ana@example.com", "12 Elm Street", "Elm Street", "1001")
QUESTIONS = ("Where does Ana Lopez live?",
             "What does the customer on Elm Street like to read?",
             "Which customers ordered a novel this month?")
CUSTOMERS = {"C1": ("Ana Lopez", "ana@example.com", "12 Elm Street", "sci-fi", [("1001", "novel")]),
             "C2": ("Ben Carter", "ben@example.com", "9 Oak Road", "cookbooks", [("1002", "cookbook")]),
             "C3": ("Cara Diaz", "cara@example.com", "4 Pine Lane", "poetry", [("1003", "novel")])}
MODEL = botocore.session.get_session().get_service_model("bedrock-agentcore")


class FakeMemory:
    """Stands in for the bedrock-agentcore client. Rejects any call that would not pass validation."""

    def __init__(self):
        self.records, self.events, self.deleted_events, self.fail_batch = [], [], [], False

    def _check(self, operation, **params):
        validate_parameters(params, MODEL.operation_model(operation).input_shape)

    def list_memory_records(self, **p):
        self._check("ListMemoryRecords", **p)
        path = p["namespacePath"]
        return {"memoryRecordSummaries": [r for r in self.records
                                          if any(n.startswith(path) for n in r["namespaces"])]}

    def batch_delete_memory_records(self, **p):
        self._check("BatchDeleteMemoryRecords", **p)
        ids = {r["memoryRecordId"] for r in p["records"]}
        if self.fail_batch:
            return {"successfulRecords": [], "failedRecords": [{"memoryRecordId": i} for i in ids]}
        self.records = [r for r in self.records if r["memoryRecordId"] not in ids]
        return {"successfulRecords": [{"memoryRecordId": i} for i in ids], "failedRecords": []}

    def list_sessions(self, **p):
        self._check("ListSessions", **p)
        sessions = {e["sessionId"] for e in self.events if e["actorId"] == p["actorId"]}
        return {"sessionSummaries": [{"sessionId": s, "actorId": p["actorId"]} for s in sorted(sessions)]}

    def list_events(self, **p):
        self._check("ListEvents", **p)
        return {"events": [e for e in self.events
                           if e["actorId"] == p["actorId"] and e["sessionId"] == p["sessionId"]]}

    def delete_event(self, **p):
        self._check("DeleteEvent", **p)
        self.events = [e for e in self.events if e["eventId"] != p["eventId"]]
        self.deleted_events.append(p["eventId"])
        return {"eventId": p["eventId"]}


def make_world(**kwargs):
    db = boto3.resource("dynamodb", region_name="us-east-1")
    for name, keys in (("source", ("pk", "sk")), ("copies", ("pk",)), ("registry", ("pk", "sk")),
                       ("tombstones", ("pk",))):
        db.create_table(TableName=name, BillingMode="PAY_PER_REQUEST",
                        KeySchema=[{"AttributeName": k, "KeyType": t} for k, t in zip(keys, ("HASH", "RANGE"))],
                        AttributeDefinitions=[{"AttributeName": k, "AttributeType": "S"} for k in keys])
    s3 = boto3.client("s3", region_name="us-east-1")
    s3.create_bucket(Bucket="docs")
    s3.put_bucket_versioning(Bucket="docs", VersioningConfiguration={"Status": "Enabled"})
    memory = FakeMemory()
    world = World(db, s3, "docs", memory, "BookshopMemory-abc123XYZ0", **kwargs)
    for cid, (name, email, address, reads, orders) in CUSTOMERS.items():
        world.add_customer(cid, name, email, address, reads, orders)
    world.make_index()
    world.build_summary()
    world.save_copy("answer", "where does ana lopez live", "12 Elm Street.", {"C1"})
    world.save_copy("answer", "what does the customer on elm street like to read",
                    "She likes sci-fi; her orders go to Elm Street.", {"C1"})
    world.save_copy("answer", "which customers ordered a novel this month", "Ana Lopez and Cara Diaz.", {"C1", "C3"})
    world.save_document("chat/L1.txt", "support chat: Ana Lopez asked about order 1001", {"C1"})
    world.save_document("chat/L2.txt", "support chat: Ben Carter asked about order 1002", {"C2"})
    memory.records = [
        {"memoryRecordId": record_id(1), "namespaces": ["/customers/C1/facts/"],
         "content": {"text": "Customer on Elm Street prefers sci-fi and asked for gift wrap."}},
        {"memoryRecordId": record_id(2), "namespaces": ["/customers/C2/facts/"],
         "content": {"text": "Customer on Oak Road prefers cookbooks."}}]
    memory.events = [{"actorId": "C1", "sessionId": "s1", "eventId": "e1"},
                     {"actorId": "C1", "sessionId": "s2", "eventId": "e2"},
                     {"actorId": "C2", "sessionId": "s3", "eventId": "e3"}]
    return world, memory


def record_id(n):
    return f"mem-rec-{n:032d}"      # the API requires at least 40 characters


def leaks(world):
    return sum(any(m.lower() in world.ask(q).lower() for m in MARKERS) for q in QUESTIONS)


@mock_aws
class ErasureTests(unittest.TestCase):
    def setUp(self):
        self.reindexed = []
        self.world, self.memory = make_world(reindex=lambda: self.reindexed.append(1))

    def test_before_erasure_all_three_questions_leak(self):
        self.assertEqual(leaks(self.world), 3)
        self.assertEqual(self.world.holders(MARKERS), ["source", "copies", "documents", "memory"])

    def test_deleting_only_the_source_leaves_the_copies(self):
        for item in self.world.source.scan()["Items"]:
            if item["pk"] == "C1":
                self.world.source.delete_item(Key={"pk": "C1", "sk": item["sk"]})
        self.assertEqual(leaks(self.world), 3)
        self.assertEqual(self.world.holders(MARKERS), ["copies", "documents", "memory"])

    def test_a_plain_s3_delete_leaves_every_version_readable(self):
        s3 = self.world.s3
        s3.delete_object(Bucket="docs", Key="kb/C1.txt")            # what most people do
        listed = [o["Key"] for o in s3.list_objects_v2(Bucket="docs", Prefix="kb/").get("Contents", [])]
        self.assertNotIn("kb/C1.txt", listed)                       # it looks deleted
        versions = s3.list_object_versions(Bucket="docs", Prefix="kb/C1.txt")
        self.assertEqual(len(versions["Versions"]), 1)              # the text is still there
        old = s3.get_object(Bucket="docs", Key="kb/C1.txt", VersionId=versions["Versions"][0]["VersionId"])
        self.assertIn(b"Ana Lopez", old["Body"].read())

    def test_erasing_by_id_clears_every_store_and_every_version(self):
        self.world.erase("C1")
        self.assertEqual(leaks(self.world), 0)
        self.assertEqual(self.world.holders(MARKERS), [])
        left = self.world.s3.list_object_versions(Bucket="docs", Prefix="kb/C1.txt")
        self.assertNotIn("Versions", left)
        self.assertNotIn("DeleteMarkers", left)
        self.assertEqual(self.reindexed, [1])

    def test_a_backup_is_the_one_copy_that_remains(self):
        self.world.backup()
        self.world.erase("C1")
        self.assertEqual(self.world.holders(MARKERS), ["backup"])

    def test_other_customers_are_untouched(self):
        self.world.erase("C1")
        self.assertIn("Oak Road", self.world.ask("Where does Ben Carter live? Oak Road"))
        self.assertEqual([r["memoryRecordId"] for r in self.memory.records], [record_id(2)])
        self.assertEqual({e["actorId"] for e in self.memory.events}, {"C2"})
        summary = self.world.copies.get_item(Key={"pk": "summary#month"})["Item"]["text"]
        self.assertIn("Ben Carter", summary)
        self.assertIn("Cara Diaz", summary)
        self.assertNotIn("Ana", summary)
        self.assertEqual(summary.count("ordered"), 2)

    def test_short_term_events_and_long_term_records_are_both_deleted(self):
        self.world.erase("C1")
        self.assertEqual(sorted(self.memory.deleted_events), ["e1", "e2"])

    def test_the_night_sync_does_not_bring_her_back(self):
        feed = [(cid, v[:4], v[4]) for cid, v in CUSTOMERS.items()]
        self.world.erase("C1")
        self.world.sync(feed)
        self.assertEqual(self.world.holders(MARKERS), [])
        self.assertEqual({c["pk"] for c in self.world.customers()}, {"C2", "C3"})

    def test_without_a_tombstone_the_sync_would_bring_her_back(self):
        feed = [(cid, v[:4], v[4]) for cid, v in CUSTOMERS.items()]
        self.world.erase("C1")
        self.world.tombstones.delete_item(Key={"pk": "C1"})
        self.world.sync(feed)
        self.assertIn("C1", {c["pk"] for c in self.world.customers()})

    def test_a_restore_replays_the_deletion_list(self):
        arn = self.world.backup()                     # taken while Ana was still a customer
        self.world.erase("C1")
        restored = self.world.restore(arn, "source-restored")
        self.assertEqual({i["pk"] for i in restored.scan()["Items"]}, {"C2", "C3"})

    def test_an_interrupted_erasure_can_be_run_again(self):
        self.memory.fail_batch = True
        with self.assertRaises(RuntimeError):
            self.world.erase("C1")
        self.assertIn("memory", self.world.holders(MARKERS))
        self.assertEqual(self.world.dead(), {"C1"})   # already marked, so nothing can undo it
        self.memory.fail_batch = False
        self.world.erase("C1")
        self.assertEqual(self.world.holders(MARKERS), [])

    def test_erasing_twice_changes_nothing(self):
        self.world.erase("C1")
        self.world.erase("C1")
        self.assertEqual(self.world.holders(MARKERS), [])
        self.assertEqual(leaks(self.world), 0)

    def test_a_person_with_more_rows_than_one_page_is_fully_erased(self):
        world = self.world
        world.page_size = 1                              # one item per page
        for n in range(5):
            world.source.put_item(Item={"pk": "C1", "sk": f"order#9{n}", "item": "poster"})
            world.save_copy("note", f"N{n}", "Ana Lopez prefers posters.", {"C1"})
        world.erase("C1")
        self.assertEqual(world.holders(MARKERS), [])
        self.assertEqual(world.registry.query(KeyConditionExpression=Key("pk").eq("C1"))["Items"], [])

    def test_erasing_c1_does_not_touch_c10(self):
        self.memory.records.append(
            {"memoryRecordId": record_id(10), "namespaces": ["/customers/C10/facts/"],
             "content": {"text": "Customer C10 likes maps."}})
        self.world.erase("C1")
        self.assertIn(record_id(10), [r["memoryRecordId"] for r in self.memory.records])

    def test_a_record_in_several_namespaces_is_deleted_from_this_customers(self):
        self.memory.records[0]["namespaces"] = ["/shared/gifts/", "/customers/C1/facts/"]
        self.world.erase("C1")
        self.assertNotIn(record_id(1), [r["memoryRecordId"] for r in self.memory.records])

    def test_erasing_the_last_customer_still_finishes(self):
        for cid in ("C1", "C2", "C3"):
            self.world.erase(cid)
        self.assertEqual(self.world.holders(MARKERS + ("Ben Carter", "Cara Diaz")), [])
        self.assertEqual(len(self.reindexed), 3)          # the knowledge base was told each time

    def test_the_tombstone_holds_only_the_id(self):
        self.world.erase("C1")
        self.assertEqual(self.world.tombstones.scan()["Items"], [{"pk": "C1"}])


@mock_aws
class HandlerTests(unittest.TestCase):
    def test_erase_then_ask_through_the_handlers(self):
        import os
        import handler
        world, _ = make_world()
        os.environ.update(TABLE_PREFIX="", DOCUMENTS_BUCKET="docs", AWS_DEFAULT_REGION="us-east-1")
        os.environ.pop("MEMORY_ID", None)
        os.environ.pop("KNOWLEDGE_BASE_ID", None)
        self.assertIn("Elm Street", handler.ask_handler({"question": QUESTIONS[0]}, None)["answer"])
        self.assertEqual(handler.erase_handler({"subject": "C1"}, None), {"status": "ERASED", "subject": "C1"})
        self.assertEqual(handler.ask_handler({"question": QUESTIONS[0]}, None), {"answer": "No record found."})

    def test_a_bad_subject_is_rejected(self):
        import handler
        for subject in (None, "", "C1#x", "../C1", 7):
            self.assertEqual(handler.erase_handler({"subject": subject}, None), {"status": "REJECTED"})


if __name__ == "__main__":
    unittest.main()
