"""The tools. Every tool decides for itself who may see what, and logs the decision.

One DynamoDB table holds orders (pk "order#<id>", owner, text) and staff notes
(pk "note#<id>", text).
"""
import json
import logging

from access import Denied

audit = logging.getLogger("audit")
audit.setLevel(logging.INFO)      # the default level is WARNING, which would drop every audit line


class Shop:
    def __init__(self, table, tokens):
        self.table, self.tokens = table, tokens

    def _may_see(self, claims, tool, kind, record_id, owner=None):
        if kind == "order" and claims["role"] == "customer" and owner != claims["sub"]:
            return False
        if kind == "note" and claims["role"] != "staff":
            return False
        if "tools" in claims and tool not in claims["tools"]:
            return False
        if kind == "order" and "orders" in claims and record_id not in claims["orders"]:
            return False
        return True

    def _log(self, claims, tool, record_id, decision):
        audit.info(json.dumps({"who": f"{claims['sub']} via {claims['act']}",
                               "tool": tool, "record": record_id, "decision": decision}))

    def _get(self, token, tool, kind, record_id):
        claims = self.tokens.verify(token)
        item = self.table.get_item(Key={"pk": f"{kind}#{record_id}"},
                                   ConsistentRead=True).get("Item")
        if not item or not self._may_see(claims, tool, kind, record_id, item.get("owner")):
            self._log(claims, tool, record_id, "blocked")
            raise Denied(f"{kind} {record_id}")      # same answer for "missing" and "not yours"
        self._log(claims, tool, record_id, "allowed")
        return [{"kind": kind, "id": record_id, "text": item["text"]}]

    def get_order(self, token, order_id):
        return self._get(token, "get_order", "order", order_id)

    def get_note(self, token, note_id):
        return self._get(token, "get_note", "note", note_id)

    def search_orders(self, token, word):
        claims = self.tokens.verify(token)
        found, kwargs = [], dict(FilterExpression="begins_with(pk, :p)",
                                 ExpressionAttributeValues={":p": "order#"})
        while True:
            page = self.table.scan(**kwargs)
            for item in page["Items"]:
                order_id = item["pk"].split("#", 1)[1]
                if word.lower() in item["text"].lower() and self._may_see(claims, "search_orders", "order", order_id, item["owner"]):
                    self._log(claims, "search_orders", order_id, "allowed")
                    found.append({"kind": "order", "id": order_id, "text": item["text"]})
            if "LastEvaluatedKey" not in page:
                return found
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
