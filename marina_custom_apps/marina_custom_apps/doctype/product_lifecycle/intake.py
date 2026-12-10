"""Validation and readiness for independently recorded model intake."""

import re

import frappe
from frappe.utils import getdate


YEAR = re.compile(r"[0-9]{4}")
DESIGN_CODE = re.compile(r"[0-9]{10}")
DESIGNERS = ("Razan", "Kahdeja", "Yossra", "Mr. Hares")
QUANTITY = re.compile(r"[0-9]+")
MONEY = re.compile(r"[0-9]+(?:\.[0-9]+)?")
PHOTO = re.compile(r"/(?:private/)?files/[^\\\r\n]+")


@frappe.whitelist(methods=["GET"])
def active_intake_sizes():
    if not (frappe.has_permission("Product Lifecycle", "read") or
            frappe.has_permission("Product Lifecycle", "create")):
        frappe.throw("Product Lifecycle access is required.", frappe.PermissionError)
    return _active_sizes()


def _active_sizes():
    if not frappe.db.exists("Item Attribute", "Size"):
        return []
    master = frappe.get_cached_doc("Item Attribute", "Size")
    if master.get("disabled") or master.get("numeric_values"):
        return []
    return [row.attribute_value for row in master.item_attribute_values
            if row.attribute_value and not row.get("disabled")]


def validate_intake(doc, previous):
    picture = doc.get("intake_picture")
    if (not previous or picture) and not PHOTO.fullmatch(picture or ""):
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

    if doc.get("mood_board") and (not previous or previous.get("mood_board") != doc.mood_board):
        if not year or not doc.get("season") or (
            int(year) < 2027 or (year == "2027" and doc.season not in {"Summer", "Winter"})
        ):
            frappe.throw("New Mood Board links start with confirmed Summer 2027 intake.")

    for fieldname, label in (("quoted_unit_cost", "Quoted Unit Cost"), ("proposed_price_sar", "Proposed Price")):
        value = _number(doc.get(fieldname), MONEY, label)
        setattr(doc, fieldname, value)
    _validate_sizes(doc, previous)
    sizes = doc.get("intake_sizes") or []
    complete = sizes and all(row.size and row.ordered_quantity is not None for row in sizes)
    doc.confirmed_ordered_quantity = (
        str(sum(int(row.ordered_quantity) for row in sizes))
        if complete and doc.get("size_breakdown_confirmed") else None
    )
    doc.intake_readiness = _readiness(doc)


def _number(raw, pattern, label):
    value = "" if raw is None else str(raw).strip()
    if value and not pattern.fullmatch(value):
        frappe.throw(f"{label} must be a non-negative number in plain decimal notation.")
    return value or None


def _validate_sizes(doc, previous):
    rows = doc.get("intake_sizes") or []
    old_sizes = {row.get("name"): row.get("size") for row in (previous.get("intake_sizes") or [])} if previous else {}
    allowed = set(_active_sizes()) if any(row.get("size") for row in rows) else set()
    seen = set()
    for row in rows:
        size = (row.get("size") or "").strip()
        raw = (row.get("source_size_label") or "").strip()
        if size and size not in allowed and old_sizes.get(row.get("name")) != size:
            frappe.throw(f"Size {size} is not active in the Size master. Record it as an unmapped source size for review.")
        if not (size or raw):
            frappe.throw("Select a Size or record its unmapped source label.")
        key = ("size", size) if size else ("unmapped", raw.casefold())
        if key in seen:
            frappe.throw("Each Size or unmapped source label can appear only once.")
        seen.add(key)
        row.size = size or None
        row.source_size_label = raw or None
        row.ordered_quantity = _number(row.get("ordered_quantity"), QUANTITY, "Ordered Quantity")


def _readiness(doc):
    requirements = {
        "Item handoff": ("item_year", "season", "collection", "operational_main_group",
                         "operational_subgroup", "operational_color", "description_en", "description_ar"),
        "PO handoff": ("source_po_reference", "source_supplier", "quote_currency", "quoted_unit_cost"),
        "Price proposal": ("pricing_rule", "proposed_price_sar"),
        "Launch planning": ("drop", "planned_display_date"),
    }
    labels = {
        "item_year": "Year", "description_en": "English Description", "description_ar": "Arabic Description",
        "quoted_unit_cost": "Quoted Unit Cost", "proposed_price_sar": "Proposed Price",
        "planned_display_date": "Current Planned Model Display",
    }
    missing = {operation: [labels.get(field, field.replace("_", " ").title())
                           for field in fields if not doc.get(field)]
               for operation, fields in requirements.items()}
    total = doc.confirmed_ordered_quantity
    if total is None:
        missing["PO handoff"].append("Confirmed size quantities")
    elif int(total) <= 0:
        missing["PO handoff"].append("Positive total ordered quantity")
    if doc.get("classification_coverage") in (None, "", "Unknown"):
        missing["Item handoff"].append("Classification coverage")
    return "\n".join(f"{operation}: Pending · {', '.join(fields)}" if fields else f"{operation}: Ready"
                     for operation, fields in missing.items())
