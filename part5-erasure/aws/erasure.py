"""Erase one customer from every place the agent system keeps a copy.

Every copy is registered under the IDs of the people it was built from, so erasing a
person means walking their registry, not searching for their name.

Stores, all fictional data:
  source      DynamoDB  pk = customer ID, sk = "profile" or "order#<id>"
  copies      DynamoDB  derived copies: cached answers and the monthly summary (a set of subject IDs)
  registry    DynamoDB  pk = subject ID, sk = "copy#..." or "s3#<key>": where each copy lives
  tombstones  DynamoDB  pk = subject ID: who was erased (IDs only, no details)
  documents   S3        knowledge documents and chat transcripts, in a versioned bucket
  memory      AgentCore Memory: records under /customers/<id>/, events with actorId = <id>
"""
import re

from boto3.dynamodb.conditions import Key

STOP = {"where", "does", "what", "the", "a", "an", "of", "to", "which", "this", "at", "is", "on", "like"}


def words(text):
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP}


def norm(question):
    return " ".join(re.findall(r"[a-z0-9]+", question.lower()))


def pages(call, key, **params):
    """Every item of a paged AWS list call."""
    while True:
        page = call(**params)
        yield from page[key]
        if not page.get("nextToken"):
            return
        params["nextToken"] = page["nextToken"]


def items(table, **query):
    """Every item of a paged DynamoDB query, or of a scan when there is no query."""
    call = table.query if query else table.scan
    while True:
        page = call(**query)
        yield from page["Items"]
        if "LastEvaluatedKey" not in page:
            return
        query["ExclusiveStartKey"] = page["LastEvaluatedKey"]


class World:
    def __init__(self, db, s3, bucket, memory=None, memory_id=None, reindex=lambda: None, prefix="", page_size=None):
        self.source, self.copies = db.Table(prefix + "source"), db.Table(prefix + "copies")
        self.registry, self.tombstones = db.Table(prefix + "registry"), db.Table(prefix + "tombstones")
        self.db, self.s3, self.bucket, self.prefix = db, s3, bucket, prefix
        self.memory, self.memory_id, self.reindex = memory, memory_id, reindex
        self.backups, self.page_size = [], page_size      # page_size: only for testing paging

    # -- writing copies: every copy says which people it came from --------------
    def save_copy(self, kind, copy_id, text, subjects):
        self.copies.put_item(Item={"pk": f"{kind}#{copy_id}", "text": text, "subjects": set(subjects)})
        for subject in subjects:
            self.registry.put_item(Item={"pk": subject, "sk": f"copy#{kind}#{copy_id}"})

    def save_document(self, key, text, subjects):
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=text.encode())
        for subject in subjects:
            self.registry.put_item(Item={"pk": subject, "sk": f"s3#{key}"})

    def add_customer(self, cid, name, email, address, reads, orders=()):
        self.source.put_item(Item={"pk": cid, "sk": "profile", "name": name, "email": email,
                                   "address": address, "reads": reads})
        for order_id, item in orders:
            self.source.put_item(Item={"pk": cid, "sk": f"order#{order_id}", "item": item})

    def customers(self):
        return [i for i in items(self.source) if i["sk"] == "profile"]

    def make_index(self):
        """Knowledge documents built from the source. Your knowledge base reads these."""
        for c in self.customers():
            self.save_document(f"kb/{c['pk']}.txt", f"{c['name']}, {c['email']}, lives at "
                               f"{c['address']}, reads {c['reads']}.", {c["pk"]})
        for item in items(self.source):
            if item["sk"].startswith("order#"):
                oid = item["sk"].split("#", 1)[1]
                name = next(c["name"] for c in self.customers() if c["pk"] == item["pk"])
                self.save_document(f"kb/order-{oid}.txt", f"Order {oid} for {name}: {item['item']}.",
                                   {item["pk"]})

    def build_summary(self):
        rows = sorted((i["sk"], i["pk"], i["item"]) for i in items(self.source)
                      if i["sk"].startswith("order#"))
        people = {c["pk"]: c for c in self.customers()}
        if not rows:                                      # a stored set may not be empty
            self.copies.delete_item(Key={"pk": "summary#month"})
            return
        text = "Customers this month: " + "; ".join(
            f"{people[cid]['name']} ({people[cid]['address'].split(' ', 1)[1]}) ordered a {item}"
            for _, cid, item in rows) + "."
        self.save_copy("summary", "month", text, {cid for _, cid, _ in rows})

    # -- what the agent does ------------------------------------------------------
    def ask(self, question):
        hit = self.copies.get_item(Key={"pk": f"answer#{norm(question)}"}).get("Item")
        if hit:
            return hit["text"]
        asked, found = words(question), []
        texts = [i["text"] for i in items(self.copies) if i["pk"].startswith("summary#")]
        for obj in self.s3.list_objects_v2(Bucket=self.bucket, Prefix="kb/").get("Contents", []):
            texts.append(self.s3.get_object(Bucket=self.bucket, Key=obj["Key"])["Body"].read().decode())
        texts += [r["content"]["text"] for r in self._memory_records("/customers/")]
        found = [t for t in texts if len(asked & words(t)) >= 2]
        return " ".join(found) or "No record found."

    # -- the check: search every store for markers --------------------------------
    def holders(self, markers):
        """Stores that still hold any marker. For S3 this reads every version, not only the current one."""
        blobs = {"source": " ".join(str(i) for i in items(self.source)),
                 "copies": " ".join(str(i) for i in items(self.copies))}
        versions = []
        for page in self.s3.get_paginator("list_object_versions").paginate(Bucket=self.bucket):
            for v in page.get("Versions", []):
                body = self.s3.get_object(Bucket=self.bucket, Key=v["Key"], VersionId=v["VersionId"])["Body"]
                versions.append(body.read().decode())
        blobs["documents"] = " ".join(versions)
        blobs["memory"] = " ".join(r["content"]["text"] for r in self._memory_records("/"))
        found = [s for s, blob in blobs.items() if any(m.lower() in blob.lower() for m in markers)]
        return found + (["backup"] if self.backups else [])

    def _memory_records(self, namespace_path):
        if not self.memory:
            return []
        return list(pages(self.memory.list_memory_records, "memoryRecordSummaries",
                          memoryId=self.memory_id, namespacePath=namespace_path))

    # -- erasure ------------------------------------------------------------------
    def erase(self, subject):
        """Erase a person everywhere. Safe to run again: each step can be repeated, and a
        registry entry is removed only after its copy is gone."""
        self.tombstones.put_item(Item={"pk": subject})       # first, so no later job can undo this
        for item in list(self._of(self.source, subject)):
            self.source.delete_item(Key={"pk": item["pk"], "sk": item["sk"]})
        for entry in list(self._of(self.registry, subject)):
            self._delete_copy(entry["sk"])
            self.registry.delete_item(Key={"pk": subject, "sk": entry["sk"]})
        self._erase_memory(subject)
        self.build_summary()                                  # rebuilt from the people who remain
        self.reindex()                                        # tell the knowledge base to drop the documents

    def _of(self, table, subject):
        extra = {"Limit": self.page_size} if self.page_size else {}
        return items(table, KeyConditionExpression=Key("pk").eq(subject), **extra)

    def _delete_copy(self, locator):
        store, name = locator.split("#", 1)
        if store == "copy":
            self.copies.delete_item(Key={"pk": name})
            return
        for page in self.s3.get_paginator("list_object_versions").paginate(Bucket=self.bucket, Prefix=name):
            for v in page.get("Versions", []) + page.get("DeleteMarkers", []):
                if v["Key"] == name:          # one call per version: a plain delete only adds a marker
                    self.s3.delete_object(Bucket=self.bucket, Key=name, VersionId=v["VersionId"])

    def _erase_memory(self, subject):
        if not self.memory:
            return
        mid = self.memory_id
        for session in pages(self.memory.list_sessions, "sessionSummaries", memoryId=mid, actorId=subject):
            for event in pages(self.memory.list_events, "events", memoryId=mid,
                               sessionId=session["sessionId"], actorId=subject):
                self.memory.delete_event(memoryId=mid, sessionId=session["sessionId"],
                                         eventId=event["eventId"], actorId=subject)
        prefix = f"/customers/{subject}/"
        records = self._memory_records(prefix)
        for start in range(0, len(records), 100):
            result = self.memory.batch_delete_memory_records(memoryId=mid, records=[
                {"memoryRecordId": r["memoryRecordId"],
                 "namespace": next(n for n in r["namespaces"] if n.startswith(prefix))}
                for r in records[start:start + 100]])
            if result["failedRecords"]:
                raise RuntimeError(f"{len(result['failedRecords'])} memory records not deleted; run again")

    # -- jobs that run later ------------------------------------------------------
    def dead(self):
        return {i["pk"] for i in items(self.tombstones)}

    def sync(self, feed):
        """The nightly copy from an upstream export. It skips everyone who was erased."""
        dead = self.dead()
        for cid, profile, orders in feed:
            if cid not in dead:
                self.add_customer(cid, *profile, orders=orders)
        self.make_index()

    def backup(self):
        arn = self.db.meta.client.create_backup(TableName=self.source.name, BackupName="nightly")[
            "BackupDetails"]["BackupArn"]
        self.backups.append(arn)
        return arn

    def restore(self, arn, new_name):
        """A restore creates a new table. Replay the deletion list on it before using it."""
        self.db.meta.client.restore_table_from_backup(TargetTableName=new_name, BackupArn=arn)
        table = self.db.Table(new_name)
        for subject in self.dead():
            for item in list(items(table, KeyConditionExpression=Key("pk").eq(subject))):
                table.delete_item(Key={"pk": item["pk"], "sk": item["sk"]})
        return table
