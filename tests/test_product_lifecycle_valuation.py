import importlib
import sys
import unittest
from datetime import datetime
from types import ModuleType, SimpleNamespace
from unittest.mock import patch


class Row(SimpleNamespace):
    def get(self, key):
        return getattr(self, key, None)


class ValuationReadinessTests(unittest.TestCase):
    def setUp(self):
        path = "marina_custom_apps.marina_custom_apps.doctype.product_lifecycle.valuation"
        self.now = datetime(2026, 12, 11, 15)
        self.frappe = ModuleType("frappe")
        self.frappe.whitelist = lambda **kwargs: lambda fn: fn
        self.frappe.PermissionError = PermissionError
        self.frappe.has_permission = lambda *args: True
        self.frappe.get_list = self.records
        self.frappe.db = SimpleNamespace(count=lambda doctype, filters: 2)
        self.log = []
        self.items = [Row(name="MODEL-S", valuation_rate="19.50"), Row(name="MODEL-M", valuation_rate="20")]
        self.doc = Row(item_template="MODEL")
        utils = ModuleType("frappe.utils")
        utils.now_datetime = lambda: self.now
        utils.getdate = lambda value: value
        with patch.dict(sys.modules, {"frappe": self.frappe, "frappe.utils": utils}):
            self.module = importlib.import_module(path)
        self.addCleanup(sys.modules.pop, path, None)

    def records(self, doctype, **kwargs):
        self.log.append((doctype, kwargs))
        self.assertEqual(doctype, "Item")
        return self.items

    def test_complete_positive_rates_and_unreadable_values(self):
        self.assertEqual(self.module.valuation_readiness(self.doc)["status"], "Matched")
        self.assertEqual(len(self.log), 1)
        for value in (0, None, "", -1):
            self.items[0].valuation_rate = value
            self.assertEqual(self.module.valuation_readiness(self.doc)["status"], "Pending")
        del self.items[0].valuation_rate
        self.assertEqual(self.module.valuation_readiness(self.doc)["status"], "Pending")
        self.items.pop(0)
        self.assertIn("full set", self.module.valuation_readiness(self.doc)["detail"])

    def test_confirmed_import_requires_no_erp_queries_or_audit_fields(self):
        self.frappe.has_permission = lambda *args: False
        self.doc.valuation_import_confirmed = 1
        self.assertEqual(self.module.valuation_readiness(self.doc)["status"], "Matched")
        self.assertEqual(self.log, [])
        self.doc.valuation_import_confirmed = "0"
        self.assertEqual(self.module.valuation_readiness(self.doc)["status"], "Pending")

    def test_read_only_endpoint_uses_lifecycle_permission(self):
        self.frappe.get_doc = lambda doctype, name: self.doc
        self.doc.check_permission = lambda access: self.assertEqual(access, "read")
        self.assertEqual(self.module.get_valuation_readiness("MODEL")["status"], "Matched")
        self.frappe.has_permission = lambda *args: False
        self.assertEqual(self.module.get_valuation_readiness("MODEL")["status"], "Pending")
