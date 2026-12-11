"""Compare Item Card rates with a documented, settled landed-cost audit."""

import json

import frappe
from frappe.utils import get_datetime, now_datetime

from .tracker import number


def _result(status, detail):
    return {"status": status, "detail": detail, "checked_at": now_datetime()}


def _pending(detail):
    return _result("Pending", detail)


def valuation_readiness(doc):
    reference = (doc.get("valuation_audit_reference") or "").strip()
    cutoff = doc.get("valuation_audit_at")
    raw = doc.get("valuation_expected_rates")
    if not (reference and cutoff and raw and doc.get("item_template")):
        return _pending("Link the Item Template and provide a dated post-landed-cost audit and expected variant rates.")
    cutoff = get_datetime(cutoff)
    if cutoff > now_datetime():
        return _pending("The audit timestamp is in the future.")
    stages = {stage.stage: stage for stage in doc.stages or []}
    receipt = stages.get("Physical Receipt")
    landed = stages.get("Landed Cost")
    if not receipt or receipt.status != "Verified" or not landed or not (
        landed.status == "Verified" or
        (landed.status == "Not applicable" and (landed.exception_reason or "").strip())
    ):
        return _pending("Verify submitted receiving and landed cost, or document why landed cost is not applicable.")
    try:
        expected = _expected_rates(raw)
    except (TypeError, ValueError):
        return _pending("Use a JSON object with one positive decimal rate per exact variant code.")

    doctypes = ("Item", "Purchase Receipt", "Stock Ledger Entry", "Landed Cost Voucher", "Repost Item Valuation")
    if any(not frappe.has_permission(doctype, "read") for doctype in doctypes):
        return _pending("ERP read access is insufficient to verify valuation freshness.")
    try:
        variants = frappe.get_list(
            "Item", fields=["name", "valuation_rate"],
            filters={"variant_of": doc.item_template, "disabled": 0}, limit_page_length=0,
        )
        if not variants or {row.name for row in variants} != set(expected):
            return _pending("Audit scope must match every enabled Item variant.")
        actual = {row.name: number(row.get("valuation_rate")) for row in variants}
        if any(value is None or value <= 0 for value in actual.values()):
            return _pending("A rate is missing, zero, or masked. Confirm it under an authorized Item Card view.")
        reason = _freshness(doc, sorted(expected), cutoff)
        if reason:
            return _pending(reason)
    except frappe.PermissionError:
        return _pending("ERP read access is insufficient to verify valuation freshness.")
    if actual != expected:
        differences = sum(actual[key] != expected[key] for key in expected)
        return _result("Not Matched", f"{differences} of {len(expected)} enabled variant rates differ from the audit.")
    return _result("Matched", f"All {len(expected)} enabled Item Card rates match the documented audit.")


def _expected_rates(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate variant")
            result[key] = value
        return result

    data = json.loads(raw, object_pairs_hook=unique, parse_float=str)
    if not isinstance(data, dict) or not data:
        raise ValueError("Expected a variant map")
    rates = {key: number(value) for key, value in data.items()}
    if any(not key or value is None or value <= 0 for key, value in rates.items()):
        raise ValueError("Invalid variant or amount")
    return rates


def _freshness(doc, variants, cutoff):
    stock_filter = {"item_code": ("in", variants)}
    if frappe.get_list("Stock Ledger Entry", filters={**stock_filter, "modified": (">", cutoff),
                       "voucher_type": ("in", ["Purchase Receipt", "Purchase Invoice", "Landed Cost Voucher"])},
                       pluck="name", limit_page_length=1):
        return "A newer stock ledger update requires a fresh valuation audit."
    receipt_vouchers = frappe.get_list(
        "Stock Ledger Entry", filters={**stock_filter, "voucher_type": "Purchase Receipt", "is_cancelled": 0},
        pluck="voucher_no", distinct=True, limit_page_length=201,
    )
    if not receipt_vouchers or len(receipt_vouchers) > 200:
        return "Submitted receipt scope could not be established within the comparison limit."
    if frappe.get_list(
        "Purchase Receipt", filters={"name": ("in", receipt_vouchers), "modified": (">", cutoff)},
        pluck="name", limit_page_length=1,
    ):
        return "A purchase receipt changed after the audit."
    costs = frappe.get_list(
        "Landed Cost Item", parent_doctype="Landed Cost Voucher", distinct=True, pluck="parent",
        filters={"item_code": ("in", variants), "parenttype": "Landed Cost Voucher", "parentfield": "items"},
        limit_page_length=201,
    )
    if len(costs) > 200:
        return "Landed-cost scope exceeds the comparison limit."
    if costs and frappe.get_list(
        "Landed Cost Voucher", filters={"name": ("in", costs), "docstatus": ("in", [1, 2]),
                                        "modified": (">", cutoff)}, pluck="name", limit_page_length=1,
    ):
        return "A landed-cost voucher changed after the audit."
    voucher_scope = sorted(set(receipt_vouchers) | set(costs) | {
        row.reference_name for row in doc.evidence or []
        if row.reference_doctype in {"Purchase Receipt", "Landed Cost Voucher"} and row.reference_name
    })
    for conditions in ({"docstatus": 1, "status": ("!=", "Completed")},
                       {"docstatus": ("in", [1, 2]), "modified": (">", cutoff)}):
        if frappe.get_list(
            "Repost Item Valuation", filters=conditions,
            or_filters=[["item_code", "in", variants], ["voucher_no", "in", voucher_scope]],
            pluck="name", limit_page_length=1,
        ):
            return "A valuation repost is unsettled or changed after the audit."
    return None


@frappe.whitelist(methods=["GET"])
def get_valuation_readiness(model_code):
    doc = frappe.get_doc("Product Lifecycle", model_code)
    doc.check_permission("read")
    if not doc.has_permlevel_access_to("valuation_audit_reference"):
        frappe.throw("Valuation audit read access is required.", frappe.PermissionError)
    return valuation_readiness(doc)
