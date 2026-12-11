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
    DEPENDENCIES, RETIRED_STAGES, STATUSES, validate_stage,
)


class LifecyclePolicyTests(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 12, 9)
        self.launch = (date(2026, 12, 1), date(2026, 12, 28))
        self.status = dict.fromkeys(DEPENDENCIES, "Verified")

    def check(self, stage, status="Verified", reason=None, references={"External"}, approval=True):
        validate_stage(stage, status, reason, references, self.status, approval, self.launch, self.today)

    def test_retired_stages_are_not_verifiable(self):
        for stage in RETIRED_STAGES:
            with self.assertRaisesRegex(ValueError, "not an active"):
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

    def test_active_receipt_and_catalog_do_not_depend_on_retired_stages(self):
        self.assertEqual(DEPENDENCIES["Physical Receipt"], ("ERP PO",))
        self.assertEqual(DEPENDENCIES["Magento Data"], ("ERP Item", "Classification"))
        self.check("Physical Receipt", references={"Purchase Receipt"})
        self.check("Magento Data")

    def test_dated_evidence_is_required(self):
        with self.assertRaisesRegex(ValueError, "evidence"):
            self.check("PO Intake", "Recorded", references=set())


class DeskControllerContract(unittest.TestCase):
    def setUp(self):
        class Document(SimpleNamespace):
            def get(self, key):
                return getattr(self, key, None)

            def append(self, field, values):
                getattr(self, field).append(Document(
                    **values, exception_reason=None, reviewed_by=None, reviewed_at=None
                ))

            def _validate_links(self):
                self.link_validation_rows = [r.stage for r in self.stages + self.evidence]

            def get_doc_before_save(self):
                return None

        def throw(message):
            raise ValueError(message)

        frappe = ModuleType("frappe")
        frappe.throw = throw
        frappe.whitelist = lambda **kwargs: lambda fn: fn
        frappe.has_permission = lambda *args: False
        frappe.db = SimpleNamespace(exists=lambda *args: True)
        frappe.session = SimpleNamespace(user="desk-reviewer")
        doc = ModuleType("frappe.model.document")
        doc.Document = Document
        utils = ModuleType("frappe.utils")
        utils.getdate = lambda value=None: value or date(2026, 12, 9)
        utils.get_datetime = lambda value: value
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
        self.assertNotIn("Magento Price Upload", {row.stage for row in self.model.stages})
        self.assertTrue(all(r.status == "Unknown" for r in self.model.stages))
        self.assertEqual(self.model.classification_image, self.model.intake_picture)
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
        self.assertFalse(RETIRED_STAGES.intersection(row.stage for row in self.model.stages))

    def test_retired_sizes_and_helper_values_are_preserved(self):
        self.model.before_validate()
        self.model.intake_sizes = [type(self.model)(size="Legacy Size", ordered_quantity="0")]
        self.model.store_eligibility = "Old value"
        self.model.dispatch_to_all_stores = "No"
        self.model.mood_board = "Independent reference"
        self.model.validate()
        self.assertEqual(self.model.intake_sizes[0].ordered_quantity, "0")
        self.assertEqual(self.model.store_eligibility, "Old value")
        self.assertEqual(self.model.mood_board, "Independent reference")
        self.assertIsNone(self.model.qty_purchased)
        self.assertIsNone(self.model.received_qty)
        self.assertIsNone(self.model.total_value_sar)
        self.assertEqual(self.model.valuation_readiness_status, "Pending")
        self.model.dispatch_to_all_stores = "Large"
        with self.assertRaisesRegex(ValueError, "Yes, No, or blank"):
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

    def use_linked_item_image(self, image, *, item_code=None, readable_image=True):
        self.model.before_validate()
        self.model.item_template = self.model.model_code
        values = {"image": image, "attributes": [SimpleNamespace(attribute="Size")]}
        item = SimpleNamespace(
            has_variants=1, variant_of=None, item_code=item_code or self.model.model_code,
            get=values.get, check_permission=lambda permission: None,
            has_permlevel_access_to=lambda field: readable_image,
            meta=SimpleNamespace(get_field=lambda name: SimpleNamespace(permlevel=int(name == "image"))),
        )
        self.frappe.get_doc = lambda *args: item
        return item

    def test_new_linked_item_reuses_https_photo_without_file_or_duplicate_upload(self):
        self.model.intake_picture = None
        image = "https://images.example.com/products/R27-C033-1A.jpg?version=2"
        self.use_linked_item_image(image)
        self.frappe.db.exists = lambda *args: self.fail("Linked HTTPS must not look up File")
        self.model.validate()
        self.assertIsNone(self.model.intake_picture)
        self.assertEqual(self.model.classification_image, image)

    def test_missing_unreadable_or_malformed_item_image_cannot_satisfy_intake(self):
        self.model.intake_picture = None
        for url in (None, "https:///photo.jpg", "https://user@example.com/photo.jpg",
                    "https://example.com:bad/photo.jpg", "https://exam ple.com/photo.jpg",
                    "http://example.com/photo.jpg", "ftp://example.com/photo.jpg", "/files/card.jpg"):
            with self.subTest(url=url):
                self.use_linked_item_image(url)
                with self.assertRaisesRegex(ValueError, "Attach a Model Picture"):
                    self.model.validate()
        self.use_linked_item_image("https://images.example.com/model.jpg", readable_image=False)
        with self.assertRaisesRegex(ValueError, "Attach a Model Picture"):
            self.model.validate()

    def test_unlinked_or_mismatched_item_cannot_supply_external_intake_picture(self):
        photo = "https://images.example.com/model.jpg"
        self.model.intake_picture = photo
        self.model.before_validate()
        self.model.classification_image = photo
        with self.assertRaisesRegex(ValueError, "Attach a Model Picture"):
            self.model.validate()
        self.model.intake_picture = None
        self.use_linked_item_image(photo, item_code="OTHER-MODEL")
        with self.assertRaisesRegex(ValueError, "exact model code"):
            self.model.validate()
        item = self.use_linked_item_image(photo)
        def deny(permission):
            raise PermissionError(permission)
        item.check_permission = deny
        with self.assertRaises(PermissionError):
            self.model.validate()

    def test_linked_item_does_not_allow_an_arbitrary_manual_photo_and_file_rules_hold(self):
        self.use_linked_item_image("https://images.example.com/card.jpg")
        self.model.intake_picture = "https://images.example.com/manual.jpg"
        with self.assertRaisesRegex(ValueError, "Attach a Model Picture"):
            self.model.validate()
        self.model.intake_picture = "/private/files/model.jpg"
        self.frappe.db.exists = lambda *args: False
        with self.assertRaisesRegex(ValueError, "Upload the Model Picture"):
            self.model.validate()
        self.use_linked_item_image(None)
        self.frappe.db.exists = lambda doctype, filters: doctype == "File" and filters["file_url"] == self.model.intake_picture
        self.model.validate()
        self.assertEqual(self.model.classification_image, self.model.intake_picture)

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

    def test_existing_retired_row_and_evidence_survive_desk_save(self):
        from copy import deepcopy
        self.model.before_validate()
        self.model.append("stages", {"name": "old-stage", "stage": "Production", "status": "Verified"})
        self.model.append("evidence", {"name": "old-evidence", "stage": "Production", "external_reference": "legacy"})
        previous = deepcopy(self.model)
        self.model.get_doc_before_save = lambda: previous
        self.model._validate_links()
        self.assertNotIn("Production", self.model.link_validation_rows)
        self.model.validate()
        self.assertEqual(self.model.stages[-1].status, "Verified")
        self.assertEqual(self.model.evidence[-1].external_reference, "legacy")
        self.model.evidence.pop()
        with self.assertRaisesRegex(ValueError, "Preserve existing evidence"):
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
        self.assertEqual(form["image_field"], "classification_image")
        self.assertEqual(fields["classification_image"]["fieldtype"], "Attach Image")
        self.assertEqual(fields["classification_photo"]["hidden"], 1)
        for key in ("garment_length", "sleeve_length", "neckline", "silhouette", "pattern", "occasion_hypothesis"):
            self.assertEqual(fields[f"classification_{key}"]["fieldtype"], "Autocomplete")
        self.assertEqual(set(r["role"] for r in form["permissions"]), {"System Manager"})
        options = {r["fieldname"]: r.get("options") for r in stage["fields"]}
        self.assertEqual([s for s in options["stage"].splitlines() if s not in RETIRED_STAGES], list(DEPENDENCIES))
        self.assertEqual(set(options["stage"].splitlines()) - DEPENDENCIES.keys(), RETIRED_STAGES)
        self.assertEqual(set(options["status"].splitlines()), STATUSES)
