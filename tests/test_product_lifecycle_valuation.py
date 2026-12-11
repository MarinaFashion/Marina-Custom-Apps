import importlib
import json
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
        self.log = []
        self.items = [Row(name="MODEL-S", valuation_rate="19.50"), Row(name="MODEL-M", valuation_rate="20")]
        self.outdated_doctype = None
        self.unsettled_repost = False
        self.doc = Row(
            valuation_audit_reference="Verified import run / archived rows",
            valuation_audit_at=datetime(2026, 12, 11, 12),
            valuation_expected_rates=json.dumps({"MODEL-S": "19.50", "MODEL-M": "20.00"}),
            item_template="MODEL",
            stages=[Row(stage="Physical Receipt", status="Verified"),
                    Row(stage="Landed Cost", status="Verified")],
            evidence=[],
        )
        utils = ModuleType("frappe.utils")
        utils.get_datetime = lambda value: value
        utils.now_datetime = lambda: self.now
        utils.getdate = lambda value: value
        with patch.dict(sys.modules, {"frappe": self.frappe, "frappe.utils": utils}):
            self.module = importlib.import_module(path)
        self.addCleanup(sys.modules.pop, path, None)

    def records(self, doctype, **kwargs):
        self.log.append((doctype, kwargs))
        if doctype == "Item":
            return self.items
        if kwargs.get("filters", {}).get("modified") and doctype == self.outdated_doctype:
            return ["LATEST"]
        if doctype == "Stock Ledger Entry" and kwargs.get("pluck") == "voucher_no":
            return ["PR-1"]
        if doctype == "Landed Cost Item":
            return ["LCV-1"]
        if doctype == "Repost Item Valuation" and self.unsettled_repost:
            return ["REPOST-1"]
        return []

    def test_matches_only_complete_verified_variant_set(self):
        self.assertEqual(self.module.valuation_readiness(self.doc)["status"], "Matched")
        self.items[0].valuation_rate = 19
        self.assertEqual(self.module.valuation_readiness(self.doc)["status"], "Not Matched")
        self.items[0].valuation_rate = 0
        self.assertEqual(self.module.valuation_readiness(self.doc)["status"], "Pending")
        self.items.pop()
        self.assertIn("every enabled", self.module.valuation_readiness(self.doc)["detail"])

    def test_pending_for_new_transactions_or_unsettled_repost(self):
        for doctype in ("Stock Ledger Entry", "Purchase Receipt", "Landed Cost Voucher", "Repost Item Valuation"):
            self.outdated_doctype = doctype
            self.assertEqual(self.module.valuation_readiness(self.doc)["status"], "Pending", doctype)
        self.outdated_doctype = None
        self.unsettled_repost = True
        result = self.module.valuation_readiness(self.doc)
        self.assertIn("repost", result["detail"])
        repost = next(args for doctype, args in reversed(self.log) if doctype == "Repost Item Valuation")
        self.assertIn(["voucher_no", "in", ["LCV-1", "PR-1"]], repost["or_filters"])

    def test_readiness_gates_and_audit_inputs(self):
        self.doc.stages[0].status = "Recorded"
        self.assertEqual(self.module.valuation_readiness(self.doc)["status"], "Pending")
        self.assertEqual(self.log, [])
        self.doc.stages[0].status = "Verified"
        self.doc.stages[1].status = "Not applicable"
        self.doc.stages[1].exception_reason = ""
        self.assertEqual(self.module.valuation_readiness(self.doc)["status"], "Pending")
        self.doc.stages[1].exception_reason = "Documented local receipt"
        self.assertEqual(self.module.valuation_readiness(self.doc)["status"], "Matched")
        self.doc.valuation_expected_rates = '{"MODEL-S": 19.50, "MODEL-S": 20}'
        self.assertEqual(self.module.valuation_readiness(self.doc)["status"], "Pending")

    def test_permission_denial_and_read_only_endpoint(self):
        self.frappe.get_doc = lambda doctype, name: self.doc
        self.doc.check_permission = lambda access: self.assertEqual(access, "read")
        self.doc.has_permlevel_access_to = lambda field: field == "valuation_audit_reference"
        self.assertEqual(self.module.get_valuation_readiness("MODEL")["status"], "Matched")
        self.frappe.has_permission = lambda *args: False
        self.assertEqual(self.module.get_valuation_readiness("MODEL")["status"], "Pending")
