"""Explicit legacy tracking disposition. Workflow status and evidence are independent."""

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path
from collections import Counter, defaultdict

import frappe
from frappe.utils import now_datetime

from .display import item_display_by_template, project_item_display
from .policy import DEPENDENCIES, RETIRED_STAGES

PARENT = "Product Lifecycle"
STAGE = "Product Lifecycle Stage"
CLOSED = "Historical Closed / Not Tracked"
REOPENED = "Reopened"
CONFIRMED = "Management Confirmed"
PLAN_READY = "Plan Ready Only"
CLOSURE_VALUES = {CLOSED, CONFIRMED, PLAN_READY}
COMMON_STAGES = {
    "PO Intake", "Initial ME-QR", "QR Handoff", "Purchase Invoice", "Landed Cost", "ERP Price Upload",
}
LEGACY_STAGES = {"Magento Data", "Magento Catalog", "Final QR Redirect", "Distribution"}
BASELINE_SHA256 = "86f8134724345610cce31e9159ab2b24f27735571f30bc62d397c6699c3be009"
AUDIT_FIELDS = (
    "historical_disposition", "historical_closed_by", "historical_closed_at", "historical_closure_reason",
    "historical_reopened_by", "historical_reopened_at", "historical_reopen_reason",
)


def _reason(value):
    return value.strip() if isinstance(value, str) and len(value) <= 500 else ""


def _exact_code(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,63}", value))


@lru_cache(maxsize=1)
def _verified_baseline(site_path):
    data = Path(site_path).read_bytes()
    if hashlib.sha256(data).hexdigest() != BASELINE_SHA256:
        raise ValueError("The private management baseline file does not match the approved checksum.")
    return json.loads(data)


def baseline(required=False):
    site_path = frappe.get_site_path("private", "product_lifecycle_management_baseline.json")
    try:
        return _verified_baseline(site_path)
    except (OSError, ValueError):
        if required:
            frappe.throw("Install the checksum-verified private management baseline before closure preview or apply.")
        return {"models": {}, "known_holds": {}}


def known_hold(doc, stage):
    return stage in baseline()["known_holds"].get(doc.name, ())


def baseline_disposition(doc, stage):
    entry = baseline()["models"].get(doc.name)
    if entry != [str(doc.item_year), doc.season, doc.drop]:
        return None
    if stage in COMMON_STAGES:
        return CONFIRMED
    if entry[:2] != ["2027", "Ramadan"] and stage in LEGACY_STAGES:
        return CLOSED
    if entry == ["2027", "Ramadan", "Drop- 01"] and stage == "Distribution":
        return PLAN_READY
    return None


def operational_hold(doc, row, evidence_stages):
    if known_hold(doc, row.stage):
        return "Known damaged-stock exception requires active follow-up."
    if row.status != "Unknown" or row.stage in evidence_stages:
        return "Retain the workflow status and recorded evidence."
    if row.exception_reason or any(stage.status == "Blocked" and stage.stage not in RETIRED_STAGES for stage in doc.stages):
        return "An active workflow exception requires review."
    return None


def decide(doc, row, request, evidence_stages):
    """Plan a single change and reply using a stable result code."""
    previous = row.get("historical_disposition")
    if request["action"] == "reopen":
        if previous in CLOSURE_VALUES:
            return "Reopen", None
        return "Unchanged", "Stage is open."
    disposition = baseline_disposition(doc, row.stage)
    if not disposition:
        return "Ineligible", "Model and stage are outside the exact management baseline."
    if (str(doc.item_year), doc.season, row.status) != (
        request["year"], request["season"], request["expected_status"]
    ):
        return "Stale", "Current Year, Season or workflow status differs from the submitted preview."
    hold = operational_hold(doc, row, evidence_stages)
    if hold:
        return "Hold", hold
    if previous == disposition:
        return "Unchanged", "Stage already has the confirmed disposition."
    if previous == REOPENED and not _reason(request.get("operational_review")):
        return "Hold", "An explicitly reopened stage requires a fresh operational check."
    return "Close", None


def protect_disposition(doc, previous):
    """Reserve audit fields for the authorized service and reopen on new workflow activity."""
    old_rows = {row.get("name"): row for row in previous.stages} if previous else {}
    current_names = {row.get("name") for row in doc.stages}
    if any(row.get("historical_disposition") and row.get("name") not in current_names for row in old_rows.values()):
        frappe.throw("Preserve the existing stage row and its historical disposition.")
    evidence = {row.stage for row in doc.evidence or []}
    for row in doc.stages:
        old = old_rows.get(row.get("name"))
        if any((row.get(field) or None) != ((old and old.get(field)) or None) for field in AUDIT_FIELDS):
            frappe.throw("Use the historical disposition service to close or reopen stage tracking.")
        if old and old.get("historical_disposition") and row.stage != old.stage:
            frappe.throw("A stage with historical disposition cannot be renamed.")
        if row.stage in RETIRED_STAGES or row.get("historical_disposition") not in CLOSURE_VALUES:
            continue
        hold = operational_hold(doc, row, evidence)
        if baseline()["models"] and row.historical_disposition != baseline_disposition(doc, row.stage):
            hold = "The record scope changed since the management confirmation."
        if hold:
            row.historical_disposition = REOPENED
            row.historical_reopened_by = frappe.session.user
            row.historical_reopened_at = now_datetime()
            row.historical_reopen_reason = hold


def _requests(payload):
    entries = frappe.parse_json(payload)
    if not isinstance(entries, list) or not 1 <= len(entries) <= 200:
        frappe.throw("Supply 1 to 200 exact model-stage requests.")
    dedup = set()
    for entry in entries:
        if (not isinstance(entry, dict) or not _exact_code(entry.get("model_code"))
            or not isinstance(entry.get("stage"), str)
            or entry.get("stage") not in DEPENDENCIES
            or entry.get("action") not in ("close", "reopen")
            or not _reason(entry.get("reason"))):
            frappe.throw("Each request needs an exact model code, stage, close/reopen action and reason.")
        if entry["action"] == "close" and (
            not isinstance(entry.get("year"), str) or not isinstance(entry.get("season"), str)
            or entry.get("expected_status") != "Unknown"
        ):
            frappe.throw("Closure needs the audited Year, Season and expected Unknown workflow status.")
        key = (entry["model_code"], entry["stage"])
        if key in dedup:
            frappe.throw("Each model-stage pair may appear only once per batch.")
        dedup.add(key)
    return entries


@frappe.whitelist(methods=["POST"])
def preview_historical_disposition(entries):
    """Read-only evaluation of exact model-stage requests."""
    return _reconcile(_requests(entries))


@frappe.whitelist(methods=["POST"])
def reconcile_historical_disposition(entries):
    """Apply exact eligible dispositions in the normal request transaction."""
    frappe.only_for("System Manager")
    return _reconcile(_requests(entries), apply=True)


def _reconcile(entries, apply=False):
    if any(entry["action"] == "close" for entry in entries):
        baseline(required=True)
    grouped = defaultdict(list)
    for entry in entries:
        grouped[entry["model_code"]].append(entry)
    results = []
    for code, requests in sorted(grouped.items()):
        doc = frappe.get_doc(PARENT, code)
        doc.check_permission("write" if apply else "read")
        if apply:
            doc = frappe.get_doc(PARENT, code, for_update=True)
            doc.check_permission("write")
        stages = {row.stage: row for row in doc.stages}
        evidence = {row.stage for row in doc.evidence or []}
        changed = False
        for request in requests:
            row = stages.get(request["stage"])
            if row is None:
                frappe.throw("A requested stage is missing from its exact Lifecycle record.")
            result, detail = decide(doc, row, request, evidence)
            if apply and result in {"Close", "Reopen"}:
                _write_disposition(doc, row, request, result)
                changed = True
            results.append({"model_code": code, "stage": row.stage, "workflow_status": row.status,
                            "result": result, "detail": detail,
                            "disposition": baseline_disposition(doc, row.stage) if result == "Close"
                            else REOPENED if result == "Reopen" else row.get("historical_disposition")})
        if changed:
            # Bump parent modification for standard optimistic timestamp checks and dashboard refresh.
            frappe.db.set_value(PARENT, doc.name, "modified", now_datetime())
            frappe.clear_document_cache(PARENT, doc.name)
    return {"applied": apply, "counts": dict(Counter(row["result"] for row in results)), "results": results}


def _write_disposition(doc, row, request, result):
    reason = _reason(request["reason"])
    if result == "Close":
        review = _reason(request.get("operational_review"))
        values = {
            "historical_disposition": baseline_disposition(doc, row.stage), "historical_closed_at": now_datetime(),
            "historical_closed_by": frappe.session.user,
            "historical_closure_reason": "\n".join(
                part for part in (f"Management baseline {baseline()['approved_on']}.", reason, review) if part
            ),
        }
    else:
        values = {
            "historical_disposition": REOPENED, "historical_reopened_at": now_datetime(),
            "historical_reopened_by": frappe.session.user, "historical_reopen_reason": reason,
        }
    frappe.db.set_value(STAGE, row.name, values)


def project_stage(status, disposition, exception_reason=None):
    if disposition in CLOSURE_VALUES and status == "Unknown" and not exception_reason:
        return disposition
    if status == "Blocked" or (status == "Unknown" and (exception_reason or disposition == REOPENED)):
        return "Action required"
    if status == "Unknown":
        return "Pending"
    return status


@frappe.whitelist(methods=["GET"])
def get_stage_dispositions(model_codes):
    """Project at most 50 exact, readable parent records for the dashboard."""
    codes = frappe.parse_json(model_codes)
    if (not isinstance(codes, list) or not 1 <= len(codes) <= 50
        or any(not _exact_code(code) for code in codes) or len(codes) != len(set(codes))):
        frappe.throw("Supply 1 to 50 distinct exact Product Lifecycle model codes.")
    parents = frappe.get_list(PARENT, filters={"name": ("in", codes)},
                              fields=["name", "item_year", "season", "drop", "item_template"], limit_page_length=50)
    models = {row.name: {"model_code": row.name, "stages": []} for row in parents}
    parent_rows = {row.name: row for row in parents}
    if not models:
        return {"counts": {}, "models": []}
    scope = {"parent": ("in", list(models)), "parenttype": PARENT, "parentfield": "stages"}
    display = item_display_by_template(row.item_template for row in parents)
    # Child rows are scoped to parents authorized by get_list. Only level-0 fields are projected.
    scope["stage"] = ("in", list(DEPENDENCIES))
    rows = frappe.get_all(STAGE, filters=scope,
                          fields=["parent", "stage", "status", "historical_disposition", "exception_reason"],
                          limit_page_length=50 * len(DEPENDENCIES), order_by="parent asc, idx asc")
    counts = Counter()
    blocked = {row.parent for row in rows if row.status == "Blocked" and row.stage not in RETIRED_STAGES}
    for row in rows:
        if row.stage in RETIRED_STAGES:
            continue
        disposition = row.historical_disposition
        if disposition in CLOSURE_VALUES and (
            baseline_disposition(parent_rows[row.parent], row.stage) != disposition
            or row.parent in blocked or known_hold(parent_rows[row.parent], row.stage)
        ):
            disposition = REOPENED
        exception = row.exception_reason or known_hold(parent_rows[row.parent], row.stage)
        view = project_stage(row.status, disposition, exception)
        models[row.parent]["stages"].append({"stage": row.stage, "workflow_status": row.status,
                                             "disposition": row.historical_disposition, "tracking": view})
        counts[view] += 1
    for code, model in models.items():
        template = parent_rows[code].item_template
        model["item_display"] = display.get(template) or project_item_display(None, linked=bool(template))
        model["counts"] = dict(Counter(row["tracking"] for row in model["stages"]))
    return {"counts": dict(counts), "models": list(models.values())}
