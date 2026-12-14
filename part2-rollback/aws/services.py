"""The services the agent changes: hold, charge, courier label, email.

One DynamoDB item per (order, step) stands in for each service's record.
Put this rule inside the service that does the work, not inside the agent.
"""
import time

FINAL = "email"


class Services:
    def __init__(self, table):
        self.table = table

    def _key(self, order_id, step):
        return {"pk": f"{order_id}#{step}"}

    def _item(self, order_id, step):
        return self.table.get_item(Key=self._key(order_id, step),
                                   ConsistentRead=True).get("Item", {})

    def do(self, order_id, step):
        """Run a step once. Returns 'done', or 'refused' if the ID was closed."""
        try:
            self.table.put_item(
                Item={**self._key(order_id, step), "done_at": int(time.time())},
                ConditionExpression="attribute_not_exists(pk)")
            return "done"
        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            return "done" if self.active(order_id, step) else "refused"

    def close(self, order_id, step):
        """Close the ID. One write undoes a step that happened and blocks one
        that has not arrived yet. Safe to repeat.

        Returns 'done' only when the final step had already happened."""
        item = self.table.update_item(
            Key=self._key(order_id, step),
            UpdateExpression="SET closed_at = if_not_exists(closed_at, :now)",
            ExpressionAttributeValues={":now": int(time.time())},
            ReturnValues="ALL_NEW")["Attributes"]
        if step == FINAL and "done_at" in item:
            return "done"               # an email cannot be unsent
        return "undone"

    def active(self, order_id, step):
        """Did the step happen and is it still in effect?"""
        item = self._item(order_id, step)
        return "done_at" in item and (step == FINAL or "closed_at" not in item)
