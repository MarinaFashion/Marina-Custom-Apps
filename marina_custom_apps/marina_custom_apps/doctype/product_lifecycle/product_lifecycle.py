from collections import defaultdict
from decimal import Decimal, InvalidOperation
import re

import frappe
from frappe.model.document import Document
from frappe.utils import getdate, now_datetime

from .classification import COVERAGE_OPTIONS, WORKBOOK_OPTIONS, item_card_conflicts
from .image import lifecycle_image
from .history import protect_disposition
from .intake import validate_intake
from .tracker import refresh_tracker
from .valuation import valuation_readiness
from .policy import DEPENDENCIES, DESIGN_EVIDENCE, NATIVE_EVIDENCE, RETIRED_STAGES, validate_stage


class ProductLifecycle(Document):
    def before_naming(self):
        self.model_code = (self.model_code or "").strip().upper()

    def before_validate(self):
        self.before_naming()
        present = {row.stage for row in self.stages or []}
        for name in DEPENDENCIES:
            if name not in present:
                self.append("stages", {"stage": name, "status": "Unknown"})

    def _validate_links(self):
        # Historical references may no longer resolve. The controller separately
        # guards every retired row against additions, changes and deletion.
        stages, evidence = self.stages, self.evidence
        try:
            self.stages = [row for row in stages or [] if row.stage not in RETIRED_STAGES]
            self.evidence = [row for row in evidence or [] if row.stage not in RETIRED_STAGES]
            return super()._validate_links()
        finally:
            self.stages, self.evidence = stages, evidence

    def validate(self):
        previous = self.get_doc_before_save()
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,63}", self.model_code):
            frappe.throw("Model Code must contain only letters, numbers, hyphens.")
        if self.get("currency") != "SAR":
            frappe.throw("Product Lifecycle approval currency must be SAR.")
        if (self.get("name") and self.name != self.model_code) or (previous and previous.model_code != self.model_code):
            frappe.throw("Model Code cannot be changed.")
        item = None
        if self.item_template:
            item = frappe.get_doc("Item", self.item_template)
            item.check_permission("read")
            if not item.has_variants or item.variant_of or item.item_code != self.model_code:
                frappe.throw("Item Template must be the ERP template for this exact model code.")
            if not previous or previous.item_template != self.item_template:
                attributes = [row.attribute for row in item.get("attributes") or []]
                if attributes != ["Size"]:
                    frappe.throw("A newly linked Item Template must use Size as its only variant attribute.")
        coverage = self.get("classification_coverage") or "Unknown"
        if coverage not in COVERAGE_OPTIONS:
            frappe.throw("Choose an approved Garment Coverage value.")
        self.classification_coverage = coverage
        confidence = self.get("classification_confidence") or 0
        if not 0 <= confidence <= 100:
            frappe.throw("Classification Confidence must be between 0 and 100.")
        for key, options in WORKBOOK_OPTIONS.items():
            fieldname = f"classification_{key}"
            value = self.get(fieldname)
            if not value or (previous and previous.get(fieldname) == value):
                continue
            if key not in {"source_confidence", "source_review_flag"} and value in {"Unknown", "Not applicable"}:
                continue
            if value not in options:
                frappe.throw(f"Choose a workbook dictionary value for {key.replace('_', ' ')}.")
        self.classification_conflicts = item_card_conflicts(self, item)
        item_image = None
        if item:
            field = item.meta.get_field("image")
            if field and (not field.permlevel or item.has_permlevel_access_to("image")):
                item_image = item.get("image")
        self.classification_image = (
            lifecycle_image(item_image, self.get("intake_picture"))
            or lifecycle_image(None, self.get("classification_photo"))
        )
        validate_intake(self, previous, item_image=item_image)

        stage_rows = {row.stage: row for row in self.stages}
        previous_retired = {
            row.stage: row for row in previous.stages if row.stage in RETIRED_STAGES
        } if previous else {}
        if (len(stage_rows) != len(self.stages) or stage_rows.keys() - RETIRED_STAGES != DEPENDENCIES.keys()
            or stage_rows.keys() & RETIRED_STAGES != previous_retired.keys()):
            frappe.throw("Each active stage must appear once and existing retired rows must be preserved.")
        protect_disposition(self, previous)
        statuses = {name: row.status for name, row in stage_rows.items()}
        today = getdate()
        opens = getdate(self.prelaunch_opens_on) if self.prelaunch_opens_on else None
        drop = getdate(self.first_drop_date) if self.first_drop_date else None
        if opens and drop and opens >= drop:
            frappe.throw("Pre-launch must open before the first seasonal drop.")
        approval = self._approval()
        evidence_by_stage = defaultdict(set)
        price_variant_ids = set()
        retired_evidence = {
            row.name: row for row in (previous.get("evidence") or []) if row.stage in RETIRED_STAGES
        } if previous else {}
        retained = {record.name for record in self.evidence or [] if record.stage in RETIRED_STAGES}
        if retained != retired_evidence.keys():
            frappe.throw("Preserve existing evidence for retired Product Lifecycle stages.")
        for record in self.evidence or []:
            if record.stage in RETIRED_STAGES:
                prior_record = retired_evidence[record.name]
                if any(record.get(field) != prior_record.get(field) for field in (
                    "stage", "source_date", "reference_doctype", "reference_name", "external_reference", "notes",
                )):
                    frappe.throw("Evidence for a retired Product Lifecycle stage cannot be changed.")
                continue
            kind = self._validate_evidence(record, today)
            evidence_by_stage[record.stage].add(kind)
            if kind == "Item Price":
                variant = frappe.db.get_value("Item Price", record.reference_name, "item_code")
                price_variant_ids.add(variant)
        if statuses["ERP Price Upload"] == "Verified":
            expected = set(frappe.get_list(
                "Item", filters={"variant_of": self.item_template, "disabled": 0},
                pluck="name", limit_page_length=0,
            ))
            if not expected or price_variant_ids != expected:
                frappe.throw("ERP Price Upload requires matching Item Price evidence for every enabled variant.")
        prior = {row.stage: row for row in previous.stages} if previous else {}
        for name, row in stage_rows.items():
            if name in RETIRED_STAGES:
                if any(row.get(field) != previous_retired[name].get(field)
                       for field in ("name", "status", "exception_reason", "reviewed_at", "reviewed_by")):
                    frappe.throw("Preserve the historical Product Lifecycle workflow row.")
                continue
            try:
                validate_stage(
                    name, row.status, row.exception_reason, evidence_by_stage[name],
                    statuses, approval, (opens, drop), today,
                )
            except ValueError as exc:
                frappe.throw(str(exc))
            old = prior.get(name)
            if row.status in {"Verified", "Not applicable"}:
                if old and old.status == row.status and old.exception_reason == row.exception_reason:
                    row.reviewed_at, row.reviewed_by = old.reviewed_at, old.reviewed_by
                else:
                    row.reviewed_at, row.reviewed_by = now_datetime(), frappe.session.user
            else:
                row.reviewed_at = row.reviewed_by = None
        refresh_tracker(self, approval, today)
        valuation = valuation_readiness(self)
        self.valuation_readiness_status = valuation["status"]
        self.valuation_readiness_detail = valuation["detail"]
        self.valuation_readiness_checked_at = valuation["checked_at"]

    def _approval(self):
        ref = (self.approved_price_reference or "").strip()
        if self.approved_price_sar in (None, "", 0) and not ref:
            return False
        try:
            amount = Decimal(str(self.approved_price_sar))
        except InvalidOperation:
            frappe.throw("Enter a valid approved SAR price.")
        if not amount.is_finite() or amount <= 0 or not ref:
            frappe.throw("Enter a positive approved SAR price and its approval reference together.")
        return True

    def _validate_evidence(self, row, today):
        if row.stage not in DEPENDENCIES or not row.source_date or getdate(row.source_date) > today:
            frappe.throw("Evidence needs a known stage and a date on or before today.")
        kind, name = row.reference_doctype, row.reference_name
        if not kind and not name:
            if not (row.external_reference or "").strip():
                frappe.throw("Evidence needs a linked record or an external evidence ID.")
            return "External"
        native = NATIVE_EVIDENCE.get(row.stage)
        design = kind == "Design Document" and row.stage in DESIGN_EVIDENCE
        if not name or not kind or (kind != native and not design):
            frappe.throw(f"Evidence type is incompatible with {row.stage}.")
        doc = frappe.get_doc(kind, name)
        doc.check_permission("read")
        if design:
            if doc.publication_status != "Published" or doc.get("superseded_by") or not self.design_code or not any(
                r.design_code == self.design_code for r in doc.assignments
            ):
                frappe.throw("Design evidence must be published and assigned to the linked design.")
            return kind
        if not self.item_template:
            frappe.throw("Link the ERP Item Template before attaching ERP evidence.")
        if kind == "Item":
            if doc.name != self.item_template:
                frappe.throw("ERP Item evidence must match the linked Item Template.")
        elif kind == "Item Price":
            self._verify_item_price(doc)
        else:
            if doc.docstatus != 1 or doc.get("is_return"):
                frappe.throw(f"{kind} evidence must be a submitted, non-return document.")
            if kind == "Stock Entry" and doc.purpose != "Material Transfer":
                frappe.throw("Distribution evidence requires a submitted material transfer.")
            item_codes = [line.item_code for line in doc.get("items") or [] if line.get("item_code")]
            if not any(self._belongs_to_model(code) for code in set(item_codes)):
                frappe.throw(f"{kind} evidence has no lines for this model.")
        return kind

    def _verify_item_price(self, doc):
        if not self._approval() or not self._belongs_to_model(doc.item_code, include_parent=False):
            frappe.throw("Item Price evidence needs an approved price and a variant of this model.")
        if (
            doc.price_list != "Standard Selling"
            or doc.currency != "SAR"
            or not doc.selling
            or doc.buying
            or any(doc.get(f) for f in ("customer", "supplier", "batch_no", "packing_unit"))
            or not self.price_effective_date
            or not doc.valid_from
            or getdate(doc.valid_from) != getdate(self.price_effective_date)
            or (doc.valid_upto and getdate(doc.valid_upto) < getdate(self.price_effective_date))
            or doc.uom != frappe.db.get_value("Item", doc.item_code, "stock_uom")
            or Decimal(str(doc.price_list_rate)) != Decimal(str(self.approved_price_sar))
        ):
            frappe.throw("Item Price must match the approved Standard Selling SAR amount and variant scope.")

    def _belongs_to_model(self, code, include_parent=True):
        if not code:
            return False
        if code == self.item_template:
            return include_parent
        return frappe.db.get_value("Item", code, "variant_of") == self.item_template
