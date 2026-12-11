import importlib
import json
import sys
import unittest
from datetime import date
from decimal import Decimal
from types import ModuleType, SimpleNamespace
from unittest.mock import patch


class Row(SimpleNamespace):
    def get(self, key):
        return getattr(self, key, None)


class FrappeRow(dict):
    __getattr__ = dict.get


class TrackerTests(unittest.TestCase):
    def setUp(self):
        name = "marina_custom_apps.marina_custom_apps.doctype.product_lifecycle.tracker"
        utils = ModuleType("frappe.utils")
        self.today = date(2026, 12, 11)
        utils.getdate = lambda value=None: date.fromisoformat(value) if value else self.today
        self.frappe = ModuleType("frappe")
        self.frappe.whitelist = lambda **kwargs: lambda function: function
        self.frappe.has_permission = lambda *args: True
        self.frappe.PermissionError = PermissionError
        self.frappe.parse_json = json.loads
        self.frappe.throw = self.fail
        self.frappe.get_list = self.get_list
        self.frappe.db = SimpleNamespace(count=lambda dt, filters: len(self.get_list(dt, filters)))
        with patch.dict(sys.modules, {"frappe": self.frappe, "frappe.utils": utils}):
            self.tracker = importlib.import_module(name)
        self.addCleanup(sys.modules.pop, name, None)
        self.records = {
            "Product Lifecycle": [{"name": "MODEL", "model_code": "MODEL", "item_template": "MODEL",
                                   "approved_price_sar": 209, "price_effective_date": "2027-01-01"}],
            "Item": [
                {"name": "MODEL", "item_code": "MODEL", "has_variants": 1, "disabled": 0},
                {"name": "MODEL-S", "variant_of": "MODEL", "disabled": 0, "stock_uom": "Nos"},
                {"name": "MODEL-M", "variant_of": "MODEL", "disabled": 0, "stock_uom": "Nos"},
                {"name": "MODEL-L", "variant_of": "MODEL", "disabled": 1, "stock_uom": "Nos"},
            ],
            "Item Price": [self.price("MODEL-S"), self.price("MODEL-M")],
        }

    @staticmethod
    def price(item, **overrides):
        return {
            "name": f"IP-{item}", "item_code": item, "price_list_rate": 209,
            "price_list": "Standard Selling", "currency": "SAR", "selling": 1, "buying": 0,
            "uom": "Nos", "valid_from": None, "valid_upto": None,
            "customer": None, "supplier": None, "batch_no": None, "packing_unit": 0,
            **overrides,
        }

    def get_list(self, doctype, filters, fields=None, **kwargs):
        def matches(row, key, value):
            return row.get(key) in value[1] if isinstance(value, tuple) else row.get(key) == value

        return [
            FrappeRow({key: row[key] for key in fields if key in row}) if fields else row
            for row in self.records[doctype] if all(matches(row, k, v) for k, v in filters.items())
        ]

    def readiness(self):
        return self.tracker.get_selling_price_readiness('["MODEL"]')["models"][0]

    def test_value_precedence_and_known_zero(self):
        total = self.tracker.total_value
        self.assertEqual(total(Decimal(209), Decimal(199), Decimal(0), Decimal(15)), Decimal(0))
        self.assertEqual(total(None, Decimal(199), None, Decimal(15)), Decimal(2985))
        self.assertEqual(total(Decimal(209), Decimal(199), Decimal(4), Decimal(15)), Decimal(836))
        self.assertIsNone(total(None, None, Decimal(4), Decimal(15)))
        self.assertIsNone(total(Decimal(209), None, None, None))

    def test_multiple_orders_and_receipts_do_not_double_count(self):
        order1 = Row(name="PO1", company="A", items=[
            Row(item_code="MODEL-S", stock_qty=12, received_qty=2, conversion_factor=2, stock_uom="Nos"),
            Row(item_code="OTHER", stock_qty=99, received_qty=99, conversion_factor=1, stock_uom="Nos"),
        ])
        order2 = Row(name="PO2", company="A", items=[
            Row(item_code="MODEL-M", stock_qty=8, received_qty=0, conversion_factor=1, stock_uom="Nos"),
        ])
        receipt = Row(company="A", items=[
            Row(item_code="MODEL-S", stock_qty=4, purchase_order="PO1", stock_uom="Nos"),
            Row(item_code="MODEL-S", stock_qty=10, purchase_order="OTHER-PO", stock_uom="Nos"),
        ])
        notes = []
        self.assertEqual(self.tracker.order_totals([order1, order2], [receipt], {"MODEL-S", "MODEL-M"}, notes),
                         (Decimal(20), Decimal(4), True, True))
        self.assertEqual(len(notes), 2)
        order2.company = "B"
        self.assertEqual(self.tracker.order_totals([order1, order2], [receipt], {"MODEL-S", "MODEL-M"}, []),
                         (None, None, True, True))

    def test_price_status_for_variants(self):
        variants = {"MODEL-S": "Nos", "MODEL-M": "Nos"}
        small = Row(item_code="MODEL-S", uom="Nos", price_list_rate=209)
        medium = Row(item_code="MODEL-M", uom="Nos", price_list_rate=209)
        compare = self.tracker.compare_prices
        self.assertEqual(compare(variants, [small], Decimal(209)), "Pending")
        self.assertEqual(compare(variants, [small, medium], Decimal(209)), "Matched")
        medium.price_list_rate = 219
        self.assertEqual(compare(variants, [small, medium], Decimal(209)), "Not Matched")
        conflict = Row(item_code="MODEL-M", uom="Nos", price_list_rate=209)
        self.assertEqual(compare(variants, [small, medium, conflict], Decimal(209)), "Pending")


    def test_active_records_ignore_planned_date_and_provide_exact_evidence(self):
        self.records["Item Price"].extend([
            self.price("MODEL-S", valid_from="2026-12-12"),
            self.price("MODEL-S", valid_upto="2026-12-10"),
            self.price("MODEL-S", customer="Specific Customer"),
            self.price("MODEL-S", uom="Box"),
            self.price("MODEL-S", currency="USD"),
        ])
        self.records["Item Price"][0]["valid_from"] = "2026-12-11"
        self.records["Item Price"][1]["valid_upto"] = "2026-12-11"
        result = self.readiness()
        self.assertEqual(result["status"], "Matched")
        self.assertEqual({r["item_price"] for r in result["evidence"]}, {"IP-MODEL-M", "IP-MODEL-S"})
        self.assertEqual(self.records["Product Lifecycle"][0]["price_effective_date"], "2027-01-01")

    def test_missing_and_overlapping_eligible_records_are_pending(self):
        original = self.records["Item Price"].copy()
        self.records["Item Price"].append(self.price("MODEL-S", name="IP-DUPLICATE"))
        self.assertIn("1 overlapping", self.readiness()["detail"])
        self.records["Item Price"] = original[:1]
        self.assertIn("1 missing", self.readiness()["detail"])

    def test_price_change_reconciles_current_state(self):
        self.records["Product Lifecycle"][0]["approved_price_sar"] = 219
        self.assertEqual(self.readiness()["status"], "Not Matched")
        self.records["Product Lifecycle"][0]["approved_price_sar"] = None
        self.assertEqual(self.readiness()["status"], "Pending")

    def test_partial_scope_or_denied_fields_do_not_expose_evidence(self):
        self.frappe.db.count = lambda dt, filters: len(self.get_list(dt, filters)) + (dt == "Item Price")
        result = self.readiness()
        self.assertEqual(result["status"], "Pending")
        self.assertEqual(result["evidence"], [])
        self.frappe.has_permission = lambda *args: False
        self.assertEqual(self.readiness()["status"], "Pending")
        self.records["Product Lifecycle"].clear()
        self.assertEqual(self.tracker.get_selling_price_readiness('["MODEL"]')["models"], [])


    def test_unlinked_positive_receipt_does_not_change_selected_po_quantity(self):
        order = Row(name="PO1", company="A", items=[
            Row(item_code="MODEL-S", stock_qty=12, received_qty=2, conversion_factor=1, stock_uom="Nos"),
        ])
        unrelated_receipt = Row(company="A", items=[
            Row(item_code="MODEL-S", stock_qty=5, purchase_order=None, stock_uom="Nos"),
        ])
        ordered, received, created, receiving = self.tracker.order_totals(
            [order], [unrelated_receipt], {"MODEL-S"}, [],
        )
        self.assertEqual((ordered, received, created, receiving), (Decimal(12), Decimal(2), True, True))
        unrelated_receipt.items[0].stock_qty = 0
        self.assertFalse(self.tracker.order_totals([order], [unrelated_receipt], {"MODEL-S"}, [])[3])

    def test_normal_tracker_refresh_uses_submitted_receipt_without_adopting_qty(self):
        doc = Row(item_template="MODEL", model_code="MODEL", purchase_order=None,
                  evidence=[], approved_price_sar=None, receiving="No", proposed_price_sar=209)
        def query(doctype, filters, **kwargs):
            if doctype == "Item":
                return ["MODEL-S"]
            self.assertEqual(doctype, "Purchase Receipt")
            self.assertIn(["Purchase Receipt", "docstatus", "=", 1], filters)
            self.assertIn(["Purchase Receipt", "is_return", "=", 0], filters)
            self.assertIn(["Purchase Receipt Item", "stock_qty", ">", 0], filters)
            self.assertIn(["Purchase Receipt Item", "item_code", "in", ["MODEL", "MODEL-S"]], filters)
            self.assertEqual(kwargs["limit_page_length"], 1)
            return ["PR-1"]
        self.frappe.get_list = query
        self.frappe.db.count = lambda *args, **kwargs: 1
        self.tracker.refresh_tracker(doc, False, self.today)
        self.assertEqual((doc.receiving, doc.received_qty, doc.qty_purchased), ("Yes", None, None))
        self.frappe.has_permission = lambda dt, action: dt == "Item"
        self.tracker.refresh_tracker(doc, False, self.today)
        self.assertEqual(doc.receiving, "Yes")
