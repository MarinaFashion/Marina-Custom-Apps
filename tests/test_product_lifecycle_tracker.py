import importlib
import sys
import unittest
from decimal import Decimal
from types import ModuleType, SimpleNamespace
from unittest.mock import patch


class Row(SimpleNamespace):
    def get(self, key):
        return getattr(self, key, None)


class TrackerTests(unittest.TestCase):
    def setUp(self):
        name = "marina_custom_apps.marina_custom_apps.doctype.product_lifecycle.tracker"
        utils = ModuleType("frappe.utils")
        utils.getdate = lambda date: date
        with patch.dict(sys.modules, {"frappe": ModuleType("frappe"), "frappe.utils": utils}):
            self.tracker = importlib.import_module(name)
        self.addCleanup(sys.modules.pop, name, None)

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
