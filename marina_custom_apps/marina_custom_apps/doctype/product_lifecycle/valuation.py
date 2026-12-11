"""Check whether valuation is ready for a model's enabled variants."""

import frappe
from frappe.utils import now_datetime

from .tracker import number


def valuation_readiness(doc):
    status, detail = _check(doc)
    return {"status": status, "detail": detail, "checked_at": now_datetime()}


def _check(doc):
    if doc.get("valuation_import_confirmed") in (1, "1"):
        return "Matched", "Valuation import confirmed for all enabled variants of this model."
    template = doc.get("item_template")
    if not template:
        return "Pending", "Link the Item Template or confirm its completed valuation import."
    if not frappe.has_permission("Item", "read"):
        return "Pending", "Item Card valuation rates are unavailable to this user."

    filters = {"variant_of": template, "disabled": 0}
    try:
        variants = frappe.get_list(
            "Item", fields=["name", "valuation_rate"], filters=filters, limit_page_length=0,
        )
    except frappe.PermissionError:
        return "Pending", "Item Card valuation rates are unavailable to this user."
    # Check completeness without exposing the count or reading restricted Item values.
    if not variants or len(variants) != frappe.db.count("Item", filters=filters):
        return "Pending", "The full set of enabled variants could not be verified."
    rates = [number(row.get("valuation_rate")) for row in variants]
    if any(rate is None or rate <= 0 for rate in rates):
        return "Pending", "At least one enabled variant lacks a readable positive valuation rate."
    return "Matched", "Every enabled variant has a readable positive Item Card valuation rate."


@frappe.whitelist(methods=["GET"])
def get_valuation_readiness(model_code):
    doc = frappe.get_doc("Product Lifecycle", model_code)
    doc.check_permission("read")
    return valuation_readiness(doc)
