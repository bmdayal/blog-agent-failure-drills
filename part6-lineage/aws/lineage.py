"""Record which version of which record an answer relied on, at the moment it is read.

Three DynamoDB tables (all data fictional):
  records  pk = source ID, sk = "v000001"...   every version of every source record
  index    pk = source ID                       the search index: text plus the version it was built from
  lineage  pk = "answer#<id>"  sk = "read#..." or "answer"     what each answer read, written at read time
           pk = "src#<source>#<version>" or "subject#<id>", sk = answer ID    lookups for audits
"""
import time
import uuid
from decimal import Decimal

from boto3.dynamodb.conditions import Key

POLICY = "POL-RETURNS"


def num(value):
    """DynamoDB takes Decimal, not float."""
    return Decimal(str(value))


def items(table, **query):
    """Every item of a paged DynamoDB query."""
    while True:
        page = table.query(**query)
        yield from page["Items"]
        if "LastEvaluatedKey" not in page:
            return
        query["ExclusiveStartKey"] = page["LastEvaluatedKey"]


class Records:
    """Every source record keeps its full version history."""

    def __init__(self, table):
        self.table = table

    def put(self, source_id, content, subject=None, at=0):
        latest = self.latest(source_id)
        version = (int(latest["version"]) if latest else 0) + 1
        item = {"pk": source_id, "sk": f"v{version:06d}", "version": version,
                "content": content, "valid_from": num(at)}
        if subject:
            item["subject"] = subject
        self.table.put_item(Item=item, ConditionExpression="attribute_not_exists(pk)")
        return version

    def latest(self, source_id):
        found = self.table.query(KeyConditionExpression=Key("pk").eq(source_id),
                                 ScanIndexForward=False, Limit=1)["Items"]
        return found[0] if found else None

    def as_of(self, source_id, at):
        """The version that was live at time `at`, or None."""
        live = [v for v in items(self.table, KeyConditionExpression=Key("pk").eq(source_id))
                if v["valid_from"] <= at]
        return live[-1] if live else None

    def forget_subject(self, subject):
        """Erase a person's records and their history (Part 5)."""
        owned, scan = set(), dict(FilterExpression="#s = :s", ExpressionAttributeNames={"#s": "subject"},
                                  ExpressionAttributeValues={":s": subject})
        while True:
            page = self.table.scan(**scan)
            owned |= {item["pk"] for item in page["Items"]}
            if "LastEvaluatedKey" not in page:
                break
            scan["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        for source_id in owned:
            for version in list(items(self.table, KeyConditionExpression=Key("pk").eq(source_id))):
                self.table.delete_item(Key={"pk": version["pk"], "sk": version["sk"]})


class PolicyIndex:
    """Stands in for a search index. Whatever index you use must say which version it was built from."""

    def __init__(self, table, records):
        self.table, self.records = table, records

    def rebuild(self, source_id, at):
        version = self.records.as_of(source_id, at)
        self.table.put_item(Item={"pk": source_id, "text": version["content"]["text"],
                                  "source_version": version["version"], "indexed_at": num(at)})

    def search(self, source_id):
        return self.table.get_item(Key={"pk": source_id}).get("Item")


class AlreadyFinished(Exception):
    pass


class Lineage:
    def __init__(self, table):
        self.table, self.client = table, table.meta.client

    def _put(self, item, once):
        put = {"TableName": self.table.name, "Item": item}
        if once:
            put["ConditionExpression"] = "attribute_not_exists(pk)"
        return {"Put": put}

    def record_read(self, answer_id, source, version, subject, tool, args, at):
        """Write the read, and the lookups for audits, in one transaction. Call this BEFORE
        handing the data to the agent: if it fails, the agent gets nothing."""
        read = {"pk": f"answer#{answer_id}", "sk": f"read#{time.time_ns():020d}{uuid.uuid4().hex[:6]}",
                "source": source, "version": version, "tool": tool, "args": args, "at": num(at)}
        actions = [self._put(read, True),
                   self._put({"pk": f"src#{source}#{version}", "sk": answer_id}, False)]
        if subject:
            read["subject"] = subject
            actions.append(self._put({"pk": f"subject#{subject}", "sk": answer_id}, False))
        self.client.transact_write_items(TransactItems=actions)

    def finish(self, answer_id, text, at):
        """Write the answer once. A second write for the same ID is refused."""
        try:
            self.table.put_item(Item={"pk": f"answer#{answer_id}", "sk": "answer", "text": text, "at": num(at)},
                                ConditionExpression="attribute_not_exists(pk)")
        except self.client.exceptions.ConditionalCheckFailedException:
            raise AlreadyFinished(answer_id)

    # -- the audit ---------------------------------------------------------------
    def reads_of(self, answer_id):
        found = list(items(self.table, KeyConditionExpression=Key("pk").eq(f"answer#{answer_id}")))
        return [(i["source"], int(i["version"]), i.get("subject")) for i in found if i["sk"].startswith("read#")]

    def answers_using(self, source, version):
        return sorted(i["sk"] for i in items(self.table, KeyConditionExpression=Key("pk").eq(f"src#{source}#{version}")))

    def answers_about(self, subject):
        return sorted(i["sk"] for i in items(self.table, KeyConditionExpression=Key("pk").eq(f"subject#{subject}")))

    def redact(self, subject):
        """For a privileged job, not for the agent: blank the answer text and the arguments of
        every read of those answers, and keep what was read (source, version, subject)."""
        for answer_id in self.answers_about(subject):
            key = f"answer#{answer_id}"
            try:
                self.table.update_item(Key={"pk": key, "sk": "answer"}, UpdateExpression="SET #t = :gone",
                                       ConditionExpression="attribute_exists(pk)",
                                       ExpressionAttributeNames={"#t": "text"},
                                       ExpressionAttributeValues={":gone": "[erased]"})
            except self.client.exceptions.ConditionalCheckFailedException:
                pass                                   # an answer that never finished has no text
            for item in list(items(self.table, KeyConditionExpression=Key("pk").eq(key))):
                if item["sk"].startswith("read#"):
                    self.table.update_item(Key={"pk": key, "sk": item["sk"]}, UpdateExpression="SET #a = :none",
                                           ExpressionAttributeNames={"#a": "args"}, ExpressionAttributeValues={":none": {}})
