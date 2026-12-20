"""Change a record between the quote and the charge. Uses moto, a local AWS emulator."""
import os
import unittest

import boto3
from moto import mock_aws

import handler
from shop import Shop


class PriceOnly(Shop):
    """The tempting shortcut: check only the record you think of as the subject."""

    def _checks(self, memory):
        return super()._checks(memory)[:1]


def make_table():
    db = boto3.resource("dynamodb", region_name="us-east-1")
    return db.create_table(
        TableName="catalog", BillingMode="PAY_PER_REQUEST",
        KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": "pk", "AttributeType": "S"}])


@mock_aws
class ShopTests(unittest.TestCase):
    def setUp(self):
        self.table = make_table()
        self.shop = Shop(self.table)
        self.shop.add_book("BOOK-1")                    # $30, $5 off
        self.memory = self.shop.quote("S-1", "BOOK-1")  # the agent remembers $25

    def charges(self):
        items = self.table.scan()["Items"]
        return [i for i in items if i["pk"].startswith("charge#")]

    def test_quote_saves_the_versions_it_used(self):
        self.assertEqual(self.memory["total"], 25)
        saved = self.table.get_item(Key={"pk": "quote#S-1"})["Item"]
        self.assertEqual((saved["price_version"], saved["discount_version"]), (1, 1))

    def test_unchanged_records_allow_the_charge(self):
        self.assertEqual(self.shop.charge("S-1"), {"status": "CHARGED", "amount": 25})
        self.assertEqual(len(self.charges()), 1)

    def test_a_repeated_charge_is_not_charged_twice(self):
        self.shop.charge("S-1")
        self.assertEqual(self.shop.charge("S-1")["status"], "ALREADY_CHARGED")
        self.assertEqual(len(self.charges()), 1)

    def test_a_retry_after_a_later_change_still_reports_the_charge(self):
        self.shop.charge("S-1")
        self.shop.change_price("BOOK-1", 35)
        self.assertEqual(self.shop.charge("S-1")["status"], "ALREADY_CHARGED")
        self.assertEqual(len(self.charges()), 1)

    def test_price_change_blocks_the_charge(self):
        self.shop.change_price("BOOK-1", 35)
        result = self.shop.charge("S-1")
        self.assertEqual(result, {"status": "STALE", "changed": ["price"],
                                  "current_total": 30})
        self.assertEqual(self.charges(), [])

    def test_discount_ending_blocks_the_charge(self):
        self.shop.change_discount("BOOK-1", 0)
        result = self.shop.charge("S-1")
        self.assertEqual(result, {"status": "STALE", "changed": ["discount"],
                                  "current_total": 30})
        self.assertEqual(self.charges(), [])

    def test_both_records_changing_names_both(self):
        self.shop.change_price("BOOK-1", 35)
        self.shop.change_discount("BOOK-1", 0)
        self.assertEqual(self.shop.charge("S-1")["changed"], ["price", "discount"])

    def test_a_change_that_is_undone_is_still_stale(self):
        self.shop.change_discount("BOOK-1", 0)
        self.shop.change_discount("BOOK-1", 5)          # same total again, new version
        self.assertEqual(self.shop.charge("S-1")["status"], "STALE")
        self.assertEqual(self.charges(), [])

    def test_a_description_edit_does_not_block_the_charge(self):
        self.shop.edit_blurb("BOOK-1", "A very good book")
        self.assertEqual(self.shop.charge("S-1")["status"], "CHARGED")

    def test_a_stale_quote_stays_stale(self):
        self.shop.change_discount("BOOK-1", 0)
        self.shop.charge("S-1")
        self.assertEqual(self.shop.charge("S-1")["status"], "STALE")

    def test_a_new_quote_after_a_change_can_be_charged(self):
        self.shop.change_discount("BOOK-1", 0)
        self.assertEqual(self.shop.charge("S-1")["status"], "STALE")
        self.assertEqual(self.shop.quote("S-1", "BOOK-1")["total"], 30)
        self.assertEqual(self.shop.charge("S-1"), {"status": "CHARGED", "amount": 30})

    def test_a_removed_book_is_stale_not_a_crash(self):
        self.table.delete_item(Key={"pk": "book#BOOK-1"})
        self.assertEqual(self.shop.charge("S-1"), {
            "status": "STALE", "changed": ["price"], "current_total": None})
        self.assertEqual(self.charges(), [])

    def test_no_quote_no_charge(self):
        self.assertEqual(self.shop.charge("S-2"), {"status": "NO_QUOTE"})

    def test_unknown_book_has_no_quote(self):
        self.assertIsNone(self.shop.quote("S-1", "BOOK-404"))


@mock_aws
class ShortcutTests(unittest.TestCase):
    def test_checking_only_the_price_charges_after_the_discount_ends(self):
        shop = PriceOnly(make_table())
        shop.add_book("BOOK-1")
        shop.quote("S-1", "BOOK-1")
        shop.change_discount("BOOK-1", 0)
        self.assertEqual(shop.charge("S-1")["status"], "CHARGED")
        charged = [i for i in shop.table.scan()["Items"] if i["pk"].startswith("charge#")]
        self.assertEqual(charged[0]["amount"], 25)      # the book now costs 30


@mock_aws
class HandlerTests(unittest.TestCase):
    def setUp(self):
        Shop(make_table()).add_book("BOOK-1")
        os.environ["CATALOG_TABLE"] = "catalog"
        os.environ["AWS_DEFAULT_REGION"] = "us-east-1"

    def call(self, **event):
        return handler.handler(event, None)

    def test_quote_then_charge(self):
        self.assertEqual(self.call(action="quote", session_id="S-1", book="BOOK-1"),
                         {"status": "QUOTED", "total": 25})
        self.assertEqual(self.call(action="charge", session_id="S-1"),
                         {"status": "CHARGED", "amount": 25})

    def test_unknown_book(self):
        self.assertEqual(self.call(action="quote", session_id="S-1", book="X"),
                         {"status": "NOT_FOUND"})

    def test_bad_input_is_rejected(self):
        self.assertEqual(self.call(action="charge", session_id="a#b")["status"], "REJECTED")
        self.assertEqual(self.call(action="refund", session_id="S-1")["status"], "REJECTED")


if __name__ == "__main__":
    unittest.main()
