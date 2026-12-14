"""The workflow's own notes: which steps it was ABOUT to take, and its state."""
import time

from boto3.dynamodb.conditions import Attr

OPEN = ("RUNNING", "ROLLING_BACK")


class Journal:
    def __init__(self, table):
        self.table = table

    def _update(self, order_id, expression, names, values, condition):
        """Conditional update. Returns False if the condition did not hold."""
        try:
            self.table.update_item(
                Key={"order_id": order_id}, UpdateExpression=expression,
                ExpressionAttributeNames=names, ExpressionAttributeValues=values,
                ConditionExpression=condition)
            return True
        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            return False

    def start(self, order_id):
        """False if this order already has a workflow."""
        try:
            self.table.put_item(
                Item={"order_id": order_id, "state": "RUNNING",
                      "started_at": int(time.time())},
                ConditionExpression="attribute_not_exists(order_id)")
            return True
        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            return False

    def intend(self, order_id, step):
        """Written BEFORE the step is called. False once rollback has begun."""
        return self._update(order_id, "ADD steps :step", {"#s": "state"},
                            {":step": {step}, ":running": "RUNNING"},
                            "#s = :running")

    def move(self, order_id, new, expected):
        """Change state only if it is still one of `expected`."""
        values = {f":e{i}": state for i, state in enumerate(expected)}
        return self._update(order_id, "SET #s = :new", {"#s": "state"},
                            {":new": new, **values},
                            f"#s IN ({', '.join(values)})")

    def read(self, order_id):
        return self.table.get_item(Key={"order_id": order_id},
                                   ConsistentRead=True).get("Item", {})

    def stale(self, started_before):
        """Open orders old enough that their worker cannot still be running.
        A scan keeps the example short; use an index for real volume."""
        query = {"FilterExpression": Attr("state").is_in(list(OPEN))
                 & Attr("started_at").lt(started_before)}
        while True:
            page = self.table.scan(**query)
            yield from (item["order_id"] for item in page["Items"])
            if "LastEvaluatedKey" not in page:
                return
            query["ExclusiveStartKey"] = page["LastEvaluatedKey"]
