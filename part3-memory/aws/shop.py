"""The shop's records and the one write that decides whether a charge may happen.

One DynamoDB table holds every record, keyed by `pk`:
  book#<id>      price, description, version
  discount#<id>  amount, version
  quote#<session> what the agent remembered: total, source versions, quote_id
  charge#<quote_id> a charge that happened (at most one per quote)

Put the version check here, in the write, and not in the agent.
"""
import random
import time
import uuid

# Attribute names go through #aliases so no name can collide with a DynamoDB
# reserved word (the emulator used in the tests does not check this).
NAMES = {"#v": "version", "#p": "price", "#a": "amount", "#b": "blurb"}


def _only_conflict(error):
    """True when a cancelled transaction was cancelled for one reason: another
    transaction was using the same item. Nothing was applied, so trying again is safe."""
    codes = {r["Code"] for r in error.response.get("CancellationReasons", [])}
    return "TransactionConflict" in codes and codes <= {"TransactionConflict", "None"}


class Shop:
    def __init__(self, table, tries=3, sleep=time.sleep):
        self.table = table
        self.client = table.meta.client
        self.tries = tries              # total attempts, so 3 means 2 retries
        self.sleep = sleep

    def _run(self, operation, **request):
        """Run a transaction. Retry a few times, with jittered backoff, only when the
        sole reason for the cancellation is a conflict with another transaction.
        Any other cancellation is raised at once, and so is the last conflict."""
        for attempt in range(1, self.tries + 1):
            try:
                return operation(**request)
            except self.client.exceptions.TransactionCanceledException as error:
                if attempt == self.tries or not _only_conflict(error):
                    raise
                self.sleep(random.uniform(0, 0.05 * 2 ** attempt))

    def _key(self, kind, name):
        return {"pk": f"{kind}#{name}"}

    # -- changes to the source records (done by other parts of the shop) ------
    def add_book(self, book, price=30, discount=5):
        self.table.put_item(Item={**self._key("book", book), "price": price,
                                  "blurb": "A good book", "version": 1})
        self.table.put_item(Item={**self._key("discount", book), "amount": discount,
                                  "version": 1})

    def _bump(self, key, field, alias, value):
        """Change a decision-relevant field and move the version in the same write."""
        self.table.update_item(
            Key=key, UpdateExpression=f"SET {alias} = :x, #v = #v + :one",
            ExpressionAttributeNames={alias: field, "#v": "version"},
            ExpressionAttributeValues={":x": value, ":one": 1})

    def change_price(self, book, price):
        self._bump(self._key("book", book), "price", "#p", price)

    def change_discount(self, book, amount):
        self._bump(self._key("discount", book), "amount", "#a", amount)

    def edit_blurb(self, book, text):
        """A description edit does not move the version: it cannot change a total."""
        self.table.update_item(
            Key=self._key("book", book), UpdateExpression="SET #b = :x",
            ExpressionAttributeNames={"#b": "blurb"}, ExpressionAttributeValues={":x": text})

    # -- the agent's memory ----------------------------------------------------
    def _read_both(self, book):
        """One snapshot of both records, so their versions belong together."""
        names = [self._key("book", book), self._key("discount", book)]
        got = self._run(self.client.transact_get_items, TransactItems=[
            {"Get": {"TableName": self.table.name, "Key": key}} for key in names])
        book_item, discount_item = (r.get("Item") for r in got["Responses"])
        return book_item, discount_item

    def quote(self, session_id, book):
        """Work out the total and save it, with the version of every record it used."""
        book_item, discount_item = self._read_both(book)
        if not book_item or not discount_item:
            return None
        memory = {"quote_id": uuid.uuid4().hex, "book": book,
                  "total": int(book_item["price"] - discount_item["amount"]),
                  "price_version": book_item["version"],
                  "discount_version": discount_item["version"],
                  "saved_at": int(time.time())}
        self.table.put_item(Item={**self._key("quote", session_id), **memory})
        return memory

    def _checks(self, memory):
        """Every record the total was worked out from, none of them modified."""
        return [self._check("book", memory["book"], memory["price_version"]),
                self._check("discount", memory["book"], memory["discount_version"])]

    def _check(self, kind, name, version):
        return {"ConditionCheck": {
            "TableName": self.table.name, "Key": self._key(kind, name),
            "ConditionExpression": "#v = :v",
            "ExpressionAttributeNames": {"#v": "version"},
            "ExpressionAttributeValues": {":v": version}}}

    # -- the write ---------------------------------------------------------------
    def charge(self, session_id):
        """Charge the remembered total only if nothing it used has changed.

        The checks and the charge are one transaction: all of them apply or none."""
        memory = self.table.get_item(Key=self._key("quote", session_id),
                                     ConsistentRead=True).get("Item")
        if not memory:
            return {"status": "NO_QUOTE"}
        charge = {"Put": {
            "TableName": self.table.name,
            "Item": {**self._key("charge", memory["quote_id"]), "book": memory["book"],
                     "amount": memory["total"], "charged_at": int(time.time())},
            "ConditionExpression": "attribute_not_exists(pk)"}}
        checks = self._checks(memory)
        try:
            self._run(self.client.transact_write_items, TransactItems=[*checks, charge])
            return {"status": "CHARGED", "amount": int(memory["total"])}
        except self.client.exceptions.TransactionCanceledException as error:
            reasons = error.response["CancellationReasons"]
            if not any(r["Code"] == "ConditionalCheckFailed" for r in reasons):
                raise                           # throttled, or still conflicting: not a verdict
            if self.table.get_item(Key=self._key("charge", memory["quote_id"]),
                                   ConsistentRead=True).get("Item"):
                return {"status": "ALREADY_CHARGED", "amount": int(memory["total"])}
            moved = [name for name, r in zip(("price", "discount"), reasons)
                     if r["Code"] == "ConditionalCheckFailed"]
            return {"status": "STALE", "changed": moved, **self._fresh(memory["book"])}

    def _fresh(self, book):
        book_item, discount_item = self._read_both(book)
        if not book_item or not discount_item:      # the book was removed
            return {"current_total": None}
        return {"current_total": int(book_item["price"] - discount_item["amount"])}
