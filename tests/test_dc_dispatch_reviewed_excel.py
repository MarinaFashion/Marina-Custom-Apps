"""Regression coverage for the reviewed Excel tier exception."""
import importlib.util
from html import escape
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch


class Row(dict):
    __getattr__ = dict.get


class ReviewedDispatchRules(unittest.TestCase):
    def setUp(self):
        def throw(message):
            raise ValueError(message)

        self.warnings = []
        frappe = ModuleType("frappe")
        frappe._ = lambda text: text
        frappe.whitelist = lambda: lambda function: function
        frappe.throw = throw
        frappe.msgprint = lambda text, **kwargs: self.warnings.append(text)
        frappe.utils = ModuleType("frappe.utils")
        frappe.utils.cint = int
        frappe.utils.escape_html = escape
        path = (
            Path(__file__).resolve().parents[1]
            / "marina_custom_apps/dc_dispatch/services/planning_guard_service.py"
        )
        spec = importlib.util.spec_from_file_location("dispatch_test_guard", path)
        self.guard = importlib.util.module_from_spec(spec)
        service = "marina_custom_apps.dc_dispatch.services.tier_service"
        with patch.dict(sys.modules, {
            "frappe": frappe,
            "frappe.utils": frappe.utils,
            service: ModuleType(service),
        }):
            spec.loader.exec_module(self.guard)
        self.run = SimpleNamespace(
            revision=1,
            status="Proposal Imported",
            store_rules=[Row(
                store_warehouse="A & B", decision="Include", tier="A",
                minimum_per_variant=2, maximum_per_style=5,
            )],
        )
        self.rows = [
            Row(store_warehouse="A & B", item_template="Model", item_code="Model-S",
                final_qty=1, exclude=0, override_reason=self.guard.REVIEWED_EXCEL),
            Row(store_warehouse="A & B", item_template="Model", item_code="Model-M",
                final_qty=6, exclude=0, override_reason=self.guard.REVIEWED_EXCEL),
        ]

    def test_reviewed_warnings_survive_approval_and_creation(self):
        for status in ("Proposal Imported", "Approved", "Material Requests Created"):
            self.run.status = status
            self.guard.validate_proposal_tier_rules(self.run, lines=self.rows, show_warnings=True)
        self.assertEqual(len(self.warnings), 3)
        self.assertIn("A &amp; B / Model", self.warnings[0])
        self.assertIn("Model-S=1", self.warnings[0])
        self.assertIn("Model-M=6", self.warnings[0])
        self.assertEqual([row.final_qty for row in self.rows], [1, 6])

    def test_calculated_or_partially_marked_revision_still_rejects(self):
        self.run.status = "Calculated"
        with self.assertRaisesRegex(ValueError, "Tier Min/Max"):
            self.guard.validate_proposal_tier_rules(self.run, lines=self.rows)
        self.run.status = "Approved"
        self.rows[1]["override_reason"] = ""
        with self.assertRaisesRegex(ValueError, "Tier Min/Max"):
            self.guard.validate_proposal_tier_rules(self.run, lines=self.rows)
