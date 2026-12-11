import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch


class DisplayReadinessTests(unittest.TestCase):
    def setUp(self):
        frappe = ModuleType("frappe")
        frappe.whitelist = lambda **kw: lambda fn: fn
        frappe.PermissionError = PermissionError
        frappe.has_permission = lambda *args: True
        self.frappe = frappe
        path = (Path(__file__).resolve().parents[1]
                / "marina_custom_apps/marina_custom_apps/doctype/product_lifecycle/display.py")
        spec = importlib.util.spec_from_file_location("display_readiness_test", path)
        self.display = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"frappe": frappe}):
            spec.loader.exec_module(self.display)

    def test_exact_legacy_and_candidate_labels(self):
        project = self.display.project_item_display
        for old, new in self.display.STATUS_ALIASES.items():
            self.assertEqual(project(old, readable=True)["tracking"], project(new, readable=True)["tracking"])
        for status, (tracking, actionable) in self.display.TRACKING.items():
            row = project(status, readable=True)
            self.assertEqual((row["tracking"], row["actionable"]), (tracking, actionable))
            self.assertEqual(row["display_complete"], status[:1] in ("4", "5", "6"))
        self.assertIsNone(project("4- unrecognized", readable=True)["actionable"])

    def test_form_entry_point_has_no_inferred_display(self):
        doc = SimpleNamespace(get=lambda key: "MODEL-ITEM", check_permission=lambda action: None)
        self.frappe.get_doc = lambda *args: doc
        self.frappe.get_list = lambda *args, **kw: []
        self.assertEqual(self.display.get_item_display_readiness("MODEL")["tracking"], "Item status unavailable")
        self.frappe.has_permission = lambda *args: False
        self.assertFalse(self.display.get_item_display_readiness("MODEL")["display_complete"])
        doc.get = lambda key: None
        self.assertEqual(self.display.get_item_display_readiness("MODEL")["tracking"], "Item Template not linked")
