"""Local contract checks for the standard Frappe Desk document controller."""
import importlib
import json
import sys
import unittest
from datetime import date, datetime
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from marina_custom_apps.marina_custom_apps.doctype.product_lifecycle.classification import (
    COVERAGE_OPTIONS, WORKBOOK_OPTIONS,
)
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
        frappe.whitelist = lambda **kwargs: lambda fn: fn
        frappe.db = SimpleNamespace(exists=lambda *args: True)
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
            model_code=" r27-c033-1a ", currency="SAR", intake_picture="/private/files/model.jpg",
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
        for field in ("collection", "item_year", "season", "planned_display_date",
                      "original_planned_display_date", "quoted_unit_cost", "proposed_price_sar"):
            self.assertIsNone(self.model.get(field), field)

    def test_new_record_requires_picture_but_legacy_record_can_save(self):
        self.model.before_validate()
        self.model.intake_picture = None
        with self.assertRaisesRegex(ValueError, "Model Picture"):
            self.model.validate()
        previous = type(self.model)(model_code=self.model.model_code, stages=self.model.stages)
        self.model.get_doc_before_save = lambda: previous
        self.model.validate()

    def test_design_code_and_designer_validate_without_linking_or_season(self):
        self.model.before_validate()
        for code in (None, "", "0123456789", "1234567890"):
            self.model.design_code = code
            self.model.validate()
            self.assertEqual(self.model.design_code, code)
        for code in ("123456789", "12345678901", "A123456789", "١٢٣٤٥٦٧٨٩٠", "1234567890\n", 1234567890):
            self.model.design_code = code
            with self.assertRaisesRegex(ValueError, "exactly 10 digits"):
                self.model.validate()
        self.model.design_code = "0123456789"
        for designer in (None, "", "Razan", "Kahdeja", "Yossra", "Mr. Hares"):
            self.model.designer = designer
            self.model.validate()
            self.assertEqual(self.model.designer, designer)
        self.model.designer = "Other"
        with self.assertRaisesRegex(ValueError, "Choose a Designer"):
            self.model.validate()

    def test_invalid_historical_design_code_is_preserved_but_cannot_be_changed_to_another(self):
        self.model.before_validate()
        self.model.design_code = "LEGACY-001"
        previous = type(self.model)(**vars(self.model))
        self.model.get_doc_before_save = lambda: previous
        self.model.validate()
        self.assertEqual(self.model.design_code, "LEGACY-001")
        self.model.design_code = "LEGACY-002"
        with self.assertRaisesRegex(ValueError, "exactly 10 digits"):
            self.model.validate()
        self.model.design_code = "0123456789"
        self.model.validate()
        self.assertEqual(self.model.design_code, "0123456789")

    def test_original_display_date_survives_replanning_and_does_not_backfill(self):
        self.model.before_validate()
        first = date(2027, 1, 15)
        self.model.planned_display_date = first
        self.model.validate()
        self.assertIsNone(self.model.original_planned_display_date)
        self.model.confirm_original_display_plan = 1
        self.model.validate()
        self.assertEqual(self.model.original_planned_display_date, first)
        previous = type(self.model)(**vars(self.model))
        self.model.get_doc_before_save = lambda: previous
        self.model.planned_display_date = date(2027, 2, 1)
        self.model.original_planned_display_date = date(2027, 2, 1)
        self.model.validate()
        self.assertEqual(self.model.original_planned_display_date, first)
        self.assertIsNone(self.model.first_drop_date)

    def test_china_handover_does_not_verify_saudi_receipt(self):
        self.model.before_validate()
        self.model.china_handover_date = date(2026, 12, 5)
        self.model.china_handover_reference = "Shipping-agent receipt"
        self.model.validate()
        self.assertEqual(next(row.status for row in self.model.stages if row.stage == "Physical Receipt"), "Unknown")
        self.assertEqual(self.model.evidence, [])

    def test_launch_readiness_does_not_verify_display(self):
        self.model.before_validate()
        self.model.drop = "Drop 01"
        self.model.planned_display_date = date(2027, 1, 15)
        self.model.validate()
        self.assertIn("Launch planning: Ready", self.model.intake_readiness)
        self.assertEqual(next(row.status for row in self.model.stages if row.stage == "Display"), "Unknown")

    def test_combined_sizes_unknown_labels_and_zero_quantity(self):
        self.model.before_validate()
        self.frappe.db = SimpleNamespace(exists=lambda *args: True)
        self.frappe.get_cached_doc = lambda *args: SimpleNamespace(
            get=lambda key: None,
            item_attribute_values=[SimpleNamespace(attribute_value=value, get=lambda key: None)
                                   for value in ("S/M", "34", "F")],
        )
        self.model.intake_sizes = [
            type(self.model)(size="S/M", ordered_quantity=0),
            type(self.model)(size="34"),
            type(self.model)(source_size_label="Factory special", ordered_quantity="12"),
        ]
        self.model.validate()
        self.assertEqual(self.model.intake_sizes[0].ordered_quantity, "0")
        self.assertIsNone(self.model.intake_sizes[1].ordered_quantity)
        self.assertIn("Confirmed size quantities", self.model.intake_readiness)
        self.assertIsNone(self.model.confirmed_ordered_quantity)
        self.model.intake_sizes = [self.model.intake_sizes[0]]
        self.model.validate()
        self.assertIsNone(self.model.confirmed_ordered_quantity)
        self.model.size_breakdown_confirmed = 1
        self.model.validate()
        self.assertEqual(self.model.confirmed_ordered_quantity, "0")
        self.assertIn("Positive total ordered quantity", self.model.intake_readiness)
        self.model.intake_sizes.append(type(self.model)(size="S/M"))
        with self.assertRaisesRegex(ValueError, "only once"):
            self.model.validate()
        self.model.intake_sizes[-1].size = "Unknown Code"
        with self.assertRaisesRegex(ValueError, "not active"):
            self.model.validate()

    def test_season_and_repeat_editions_do_not_change_exact_identity(self):
        self.model.model_code = "S26-C044-1B"
        self.model.intake_picture = "/files/model.jpg"
        self.model.before_validate()
        self.model.item_year = "2027"
        self.model.season = "Ramadan"
        self.model.validate()
        previous = type(self.model)(**vars(self.model))
        self.model.get_doc_before_save = lambda: previous
        self.model.season = "Summer"
        self.model.mood_board = "MB-SUMMER"
        self.model.validate()
        self.assertIsNone(self.model.design_code)
        self.assertEqual(self.model.model_code, "S26-C044-1B")
        self.model.model_code = "S26-C044-2B"
        with self.assertRaisesRegex(ValueError, "cannot be changed"):
            self.model.validate()
        for code in ("S26-C044-2B", "S26-C044-1C"):
            self.model.get_doc_before_save = lambda: None
            self.model.model_code = code
            self.model.validate()
            self.assertEqual(self.model.model_code, code)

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

    def test_classification_can_be_recorded_before_item_creation(self):
        self.model.before_validate()
        stage = next(row for row in self.model.stages if row.stage == "Classification")
        stage.status = "Recorded"
        self.model.classification_coverage = "Full Coverage"
        self.model.classification_aesthetic = "Bold"
        self.model.classification_occasion_hypothesis = "Day Occasion / Event"
        self.model.classification_pattern = "Floral"
        self.model.classification_source_confidence = "Medium"
        self.model.classification_source_review_flag = "Review"
        self.model.classification_source_review_note = "Confirm the bodice from a second view."
        self.model.classification_confidence = 80
        self.model.evidence.append(SimpleNamespace(
            stage="Classification", source_date=date(2026, 12, 9),
            reference_doctype=None, reference_name=None, external_reference="Design review ID",
        ))
        self.model.validate()
        self.assertEqual(self.model.classification_coverage, "Full Coverage")
        self.assertEqual(self.model.classification_aesthetic, "Bold")
        self.assertEqual(self.model.classification_source_review_flag, "Review")
        self.assertEqual(self.model.classification_source_review_note, "Confirm the bodice from a second view.")
        self.assertEqual(stage.status, "Recorded")
        self.assertEqual(self.model.classification_conflicts, "")
        self.assertIsNone(self.model.item_template)

    def test_coverage_and_confidence_are_validated_on_save(self):
        self.model.before_validate()
        for coverage in COVERAGE_OPTIONS:
            self.model.classification_coverage = coverage
            self.model.validate()
        self.model.classification_coverage = "Edgy"
        with self.assertRaisesRegex(ValueError, "approved Garment Coverage"):
            self.model.validate()
        self.model.classification_coverage = "Unknown"
        self.model.classification_confidence = 101
        with self.assertRaisesRegex(ValueError, "between 0 and 100"):
            self.model.validate()

    def test_item_card_conflicts_are_computed_without_writes(self):
        self.model.before_validate()
        self.model.item_template = self.model.model_code
        self.model.classification_garment_length = "Maxi"
        self.model.classification_primary_occasion = " occasion   wear "
        self.model.classification_fabric = "Not applicable"
        self.model.classification_neckline = "Square"
        card = {"custom_item_length": "Midi", "custom_occasion": "Occasion Wear",
                "custom_fabric": "Satin", "custom_neckline": "Round",
                "attributes": [SimpleNamespace(attribute="Size")]}
        self.frappe.get_doc = lambda *args: SimpleNamespace(
            has_variants=1, variant_of=None, item_code=self.model.model_code,
            check_permission=lambda permission: None, get=card.get,
            meta=SimpleNamespace(get_field=lambda name: SimpleNamespace(
                permlevel=int(name == "custom_neckline")
            )),
        )
        self.model.validate()
        self.assertEqual(self.model.classification_conflicts, "Garment Length")
        self.assertEqual(card["custom_item_length"], "Midi")
        self.model.classification_garment_length = "Midi"
        self.model.validate()
        self.assertEqual(self.model.classification_conflicts, "")
        card["custom_item_length"] = "Mini"
        self.model.classification_garment_length = "Above knee"
        self.model.validate()
        self.assertEqual(self.model.classification_conflicts, "")

    def test_dictionary_values_are_enforced_for_new_observations(self):
        self.model.before_validate()
        for key, options in WORKBOOK_OPTIONS.items():
            fieldname = f"classification_{key}"
            for value in options:
                setattr(self.model, fieldname, value)
                self.model.validate()
            setattr(self.model, fieldname, "Unrecognized")
            with self.assertRaisesRegex(ValueError, key.replace("_", " ")):
                self.model.validate()
            setattr(self.model, fieldname, None)

    def test_existing_free_text_remains_editable_without_data_migration(self):
        self.model.before_validate()
        self.model.classification_neckline = "Gathered neck (old note)"
        previous = type(self.model)(stages=self.model.stages, model_code=self.model.model_code,
                                    classification_neckline=self.model.classification_neckline)
        self.model.get_doc_before_save = lambda: previous
        self.model.validate()
        self.model.classification_neckline = "High neck"
        self.model.validate()

    def test_form_schema_matches_controller(self):
        parent = Path(__file__).parents[1] / "marina_custom_apps/marina_custom_apps/doctype"
        form = json.loads((parent / "product_lifecycle/product_lifecycle.json").read_text())
        stage = json.loads((parent / "product_lifecycle_stage/product_lifecycle_stage.json").read_text())
        fields = {row["fieldname"]: row for row in form["fields"]}
        self.assertEqual(form["autoname"], "field:model_code")
        self.assertEqual(form["field_order"], list(fields))
        self.assertEqual(len(form["field_order"]), len(form["fields"]))
        self.assertEqual([key for key, row in fields.items() if row.get("reqd")], ["model_code"])
        self.assertEqual(fields["design_code"]["fieldtype"], "Data")
        self.assertNotIn("options", fields["design_code"])
        self.assertEqual(fields["designer"]["fieldtype"], "Select")
        self.assertEqual(fields["designer"]["options"].split("\n"), ["", "Razan", "Kahdeja", "Yossra", "Mr. Hares"])
        self.assertEqual(fields["item_template"].get("reqd", 0), 0)
        self.assertEqual(fields["approved_price_sar"]["permlevel"], 1)
        self.assertEqual(fields["classification_coverage"]["options"].splitlines(), list(COVERAGE_OPTIONS))
        self.assertEqual(fields["classification_conflicts"]["read_only"], 1)
        self.assertEqual(set(r["role"] for r in form["permissions"]), {"System Manager"})
        options = {r["fieldname"]: r.get("options") for r in stage["fields"]}
        self.assertEqual(options["stage"].splitlines(), list(DEPENDENCIES))
        self.assertEqual(set(options["status"].splitlines()), STATUSES)
