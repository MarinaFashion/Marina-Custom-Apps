"""Local contract checks for the standard Frappe Desk document controller."""
import importlib
import json
import sys
import unittest
from datetime import date, datetime
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from marina_custom_apps.marina_custom_apps.doctype.product_lifecycle.policy import (
    DEPENDENCIES, STATUSES, validate_stage,
)


class LifecyclePolicyTests(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 12, 9)
        self.launch = (date(2026, 12, 1), date(2026, 12, 28))
        self.status = dict.fromkeys(DEPENDENCIES, "Verified")

    def check(self, stage, status="Verified", reason=None, references={"External"}, approval=True):
        validate_stage(stage, status, reason, references, self.status, approval, self.launch, self.today)

    def test_parallel_production_sample_and_photography(self):
        for stage in ("Production", "Samples", "Photography"):
            self.check(stage)

    def test_dispatch_does_not_accept_external_plan(self):
        with self.assertRaisesRegex(ValueError, "Stock Entry"):
            self.check("Distribution")

    def test_qr_handoff_needs_initial_qr(self):
        self.status["Initial ME-QR"] = "Recorded"
        with self.assertRaisesRegex(ValueError, "Initial ME-QR"):
            self.check("QR Handoff")

    def test_prelaunch_waits_for_explicit_window(self):
        self.launch = (date(2026, 12, 10), date(2026, 12, 28))
        with self.assertRaisesRegex(ValueError, "pre-launch"):
            self.check("Magento Data")

    def test_approved_price_is_independent_of_import(self):
        self.status["Landed Cost"] = "Not applicable"
        self.check("Approved Price")
        with self.assertRaisesRegex(ValueError, "positive SAR"):
            self.check("Approved Price", approval=False)
        with self.assertRaisesRegex(ValueError, "Item Price"):
            self.check("ERP Price Upload")

    def test_blocked_and_optional_stages_require_reason(self):
        with self.assertRaisesRegex(ValueError, "reason"):
            self.check("Landed Cost", "Not applicable")
        with self.assertRaisesRegex(ValueError, "cannot be skipped"):
            self.check("ERP PO", "Not applicable", reason="No PO")
        self.check("Landed Cost", "Not applicable", reason="No additional costs applicable")

    def test_display_requires_posted_work_and_date(self):
        with self.assertRaisesRegex(ValueError, "first seasonal drop"):
            self.check("Display")
        self.today = self.launch[1]
        self.status["Distribution"] = "Recorded"
        with self.assertRaisesRegex(ValueError, "Distribution"):
            self.check("Display")

    def test_dated_evidence_is_required(self):
        with self.assertRaisesRegex(ValueError, "evidence"):
            self.check("PO Intake", "Recorded", references=set())


class DeskControllerContract(unittest.TestCase):
    def setUp(self):
        class Document(SimpleNamespace):
            def get(self, key):
                return getattr(self, key, None)

            def append(self, field, values):
                getattr(self, field).append(SimpleNamespace(
                    **values, exception_reason=None, reviewed_by=None, reviewed_at=None
                ))

            def get_doc_before_save(self):
                return None

        def throw(message):
            raise ValueError(message)

        frappe = ModuleType("frappe")
        frappe.throw = throw
        frappe.session = SimpleNamespace(user="desk-reviewer")
        doc = ModuleType("frappe.model.document")
        doc.Document = Document
        utils = ModuleType("frappe.utils")
        utils.getdate = lambda value=None: value or date(2026, 12, 9)
        utils.now_datetime = lambda: datetime(2026, 12, 9, 12)
        mods = {
            "frappe": frappe, "frappe.model": ModuleType("frappe.model"),
            "frappe.model.document": doc, "frappe.utils": utils,
        }
        self.patch = patch.dict(sys.modules, mods)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.frappe = frappe
        module = importlib.import_module(
            "marina_custom_apps.marina_custom_apps.doctype.product_lifecycle.product_lifecycle"
        )
        self.model = module.ProductLifecycle(
            model_code=" r27-c033-1a ", currency="SAR", collection="Ramadan",
            item_template=None, design_code=None, mood_board=None, prelaunch_opens_on=None,
            first_drop_date=None, approved_price_sar=None, approved_price_reference=None,
            stages=[], evidence=[],
        )

    def test_new_desk_document_can_precede_erp_item(self):
        self.model.before_naming()
        self.model.name = self.model.model_code
        self.model.before_validate()
        self.model.validate()
        self.assertEqual(self.model.model_code, "R27-C033-1A")
        self.assertEqual(len(self.model.stages), len(DEPENDENCIES))
        self.assertTrue(all(r.status == "Unknown" for r in self.model.stages))

    def test_verified_intake_uses_server_review_identity(self):
        self.model.before_validate()
        row = self.model.stages[0]
        row.status = "Verified"
        row.reviewed_by = "spoofed"
        self.model.evidence.append(SimpleNamespace(
            stage="PO Intake", source_date=date(2026, 12, 9),
            reference_doctype=None, reference_name=None, external_reference="Internal intake ID",
        ))
        self.model.validate()
        self.assertEqual(row.reviewed_by, "desk-reviewer")

    def test_bad_item_template_cannot_link(self):
        self.model.before_validate()
        self.model.item_template = "DIFFERENT"
        self.frappe.get_doc = lambda *a: SimpleNamespace(
            has_variants=1, variant_of=None, item_code="DIFFERENT", check_permission=lambda p: None
        )
        with self.assertRaisesRegex(ValueError, "exact model code"):
            self.model.validate()

    def test_form_schema_matches_controller(self):
        parent = Path(__file__).parents[1] / "marina_custom_apps/marina_custom_apps/doctype"
        form = json.loads((parent / "product_lifecycle/product_lifecycle.json").read_text())
        stage = json.loads((parent / "product_lifecycle_stage/product_lifecycle_stage.json").read_text())
        fields = {row["fieldname"]: row for row in form["fields"]}
        self.assertEqual(form["autoname"], "field:model_code")
        self.assertEqual(fields["item_template"].get("reqd", 0), 0)
        self.assertEqual(fields["approved_price_sar"]["permlevel"], 1)
        self.assertEqual(set(r["role"] for r in form["permissions"]), {"System Manager"})
        options = {r["fieldname"]: r.get("options") for r in stage["fields"]}
        self.assertEqual(options["stage"].splitlines(), list(DEPENDENCIES))
        self.assertEqual(set(options["status"].splitlines()), STATUSES)
