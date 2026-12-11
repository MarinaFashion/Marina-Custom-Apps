"""Validation and readiness for independently recorded model intake."""

import re

import frappe
from frappe.utils import getdate

from .image import item_has_https_image


YEAR = re.compile(r"[0-9]{4}")
DESIGN_CODE = re.compile(r"[0-9]{10}")
DESIGNERS = ("Razan", "Kahdeja", "Yossra", "Mr. Hares")
MONEY = re.compile(r"[0-9]+(?:\.[0-9]+)?")
MARGIN = re.compile(r"-?[0-9]+(?:\.[0-9]+)?")
PHOTO = re.compile(r"/(?:private/)?files/[^\\\r\n]+")


def validate_intake(doc, previous, *, item_image=None):
    picture = doc.get("intake_picture")
    if not previous and not picture and not item_has_https_image(item_image):
        frappe.throw("Attach a Model Picture to save a new Product Lifecycle record.")
    if picture and (not isinstance(picture, str) or not PHOTO.fullmatch(picture)):
        frappe.throw("Attach a Model Picture to save a new Product Lifecycle record.")
    if picture and (not previous or previous.get("intake_picture") != picture):
        if not frappe.db.exists("File", {"file_url": picture, "is_folder": 0}):
            frappe.throw("Upload the Model Picture before saving.")

    year = (doc.get("item_year") or "").strip()
    if year and not YEAR.fullmatch(year):
        frappe.throw("Year must be a four-digit confirmed year.")
    doc.item_year = year or None

    doc.original_planned_display_date = previous.get("original_planned_display_date") if previous else None
    if doc.get("confirm_original_display_plan"):
        if doc.original_planned_display_date or not doc.get("planned_display_date"):
            frappe.throw("Confirm an original plan only once and enter the current planned display date first.")
        doc.original_planned_display_date = getdate(doc.planned_display_date)
        doc.confirm_original_display_plan = 0

    code = doc.get("design_code")
    if code not in (None, "") and (not previous or previous.get("design_code") != code):
        if not isinstance(code, str) or not DESIGN_CODE.fullmatch(code):
            frappe.throw("Design Code must contain exactly 10 digits (0–9).")
    designer = doc.get("designer")
    if designer not in (None, "", *DESIGNERS):
        frappe.throw("Choose a Designer from the list or leave it blank.")

    if doc.get("dispatch_to_all_stores") not in (None, "", "Yes", "No"):
        frappe.throw("Dispatch to All Stores must be Yes, No, or blank.")

    for fieldname, label in (("cost_rmb", "Cost RMB"), ("proposed_price_sar", "Suggested Price")):
        value = _number(doc.get(fieldname), MONEY, label)
        setattr(doc, fieldname, value)
    margin = doc.get("margin_pct")
    if margin not in (None, "") and (
        not MARGIN.fullmatch(str(margin)) or not (doc.get("margin_source_reference") or "").strip()
    ):
        frappe.throw("Enter a verified Margin percentage and its source reference together.")
    doc.intake_readiness = _readiness(doc)


def _number(raw, pattern, label):
    value = "" if raw is None else str(raw).strip()
    if value and not pattern.fullmatch(value):
        frappe.throw(f"{label} must be a non-negative number in plain decimal notation.")
    return value or None


def _readiness(doc):
    requirements = {
        "Item handoff": ("item_year", "season", "collection", "operational_main_group",
                         "operational_subgroup", "operational_color", "description_en", "description_ar"),
        "PO handoff": ("source_po_reference", "source_supplier", "cost_rmb"),
        "Price proposal": ("proposed_price_sar",),
        "Launch planning": ("drop", "planned_display_date"),
    }
    labels = {
        "item_year": "Year", "description_en": "English Description", "description_ar": "Arabic Description",
        "cost_rmb": "Cost RMB", "proposed_price_sar": "Suggested Price",
        "planned_display_date": "Display Date",
    }
    missing = {operation: [labels.get(field, field.replace("_", " ").title())
                           for field in fields if not doc.get(field)]
               for operation, fields in requirements.items()}
    if doc.get("classification_coverage") in (None, "", "Unknown"):
        missing["Item handoff"].append("Classification coverage")
    return "\n".join(f"{operation}: Pending · {', '.join(fields)}" if fields else f"{operation}: Ready"
                     for operation, fields in missing.items())
