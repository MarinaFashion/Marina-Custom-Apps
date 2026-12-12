"""Materialized first Standard Selling amount; no Item Price writes."""
from collections import defaultdict

import frappe
from frappe.utils import now_datetime

PARENT = "Product Lifecycle"
FIELDS = ["name", "model_code", "item_template", "approved_price_sar",
          "first_std_price_sar", "first_std_price_checked_at", "price_list_status"]
PAGE = 40


def match_status(approved, first):
    from .tracker import number
    approved, first = number(approved), number(first)
    if not approved or approved <= 0 or not first or first <= 0:
        return "Pending"
    return "Matched" if approved == first else "Not Matched"


def first_prices(templates):
    from .tracker import _complete_rows, number
    templates = sorted(set(t for t in templates if t))
    if not templates:
        return {}
    if not all(frappe.has_permission(dt, "read") for dt in ("Item", "Item Price")):
        raise frappe.PermissionError
    scope = defaultdict(set)
    for template in templates:
        scope[template].add(template)
    for row in _complete_rows("Item", {"variant_of": ("in", templates)}, ["name", "variant_of"]):
        scope[row.variant_of].add(row.name)
    by_code = {code: template for template, codes in scope.items() for code in codes}
    fields = ["name", "item_code", "creation", "price_list_rate",
              "customer", "supplier", "batch_no", "packing_unit"]
    prices = _complete_rows("Item Price", {
        "item_code": ("in", sorted(by_code)), "price_list": "Standard Selling",
        "selling": 1, "buying": 0, "currency": "SAR",
    }, fields)
    first = {}
    for row in sorted(prices, key=lambda r: (r.creation, r.name)):
        if any(row.get(key) for key in ("customer", "supplier", "batch_no", "packing_unit")):
            continue
        amount = number(row.price_list_rate)
        # A nonpositive row is not a recorded selling price.
        if amount and amount > 0:
            first.setdefault(by_code[row.item_code], amount)
    return first


def refresh_document(doc):
    """Normal saves do not overwrite previously verified values on denied reads."""
    previous = doc.get_doc_before_save()
    try:
        first = first_prices([doc.item_template]).get(doc.item_template)
        checked = now_datetime()
    except frappe.PermissionError:
        same_template = previous and previous.item_template == doc.item_template
        first = previous.get("first_std_price_sar") if same_template else None
        checked = previous.get("first_std_price_checked_at") if same_template else None
    doc.first_std_price_sar = first
    doc.first_std_price_checked_at = checked
    doc.price_list_status = match_status(doc.approved_price_sar, first)


def refresh_records(model_codes=None, apply=False):
    """Privileged maintenance entry point (not web-exposed); previews by default."""
    if frappe.session.user != "Administrator" and "System Manager" not in frappe.get_roles():
        raise frappe.PermissionError
    if not all(frappe.has_permission(dt, permission) for dt, permission in
               ((PARENT, "read"), (PARENT, "write"), ("Item", "read"), ("Item Price", "read"))):
        raise frappe.PermissionError
    from .tracker import number
    from collections import Counter
    if model_codes is not None:
        model_codes = list(dict.fromkeys(model_codes))
        if not model_codes or len(model_codes) > 5000:
            raise ValueError("Supply 1 to 5000 explicit model codes.")
    stats = Counter()
    last = ""
    while True:
        filters = []
        if last:
            filters.append(["name", ">", last])
        if model_codes is not None:
            filters.append(["name", "in", model_codes])
        rows = frappe.get_list(PARENT, filters=filters, fields=FIELDS, order_by="name asc", limit_page_length=PAGE)
        if not rows:
            break
        prices = first_prices([row.item_template for row in rows])
        now = now_datetime()
        for row in rows:
            amount = prices.get(row.item_template)
            status = match_status(row.approved_price_sar, amount)
            stats[status] += 1
            if not apply:
                continue
            if ((number(row.first_std_price_sar) or None) == amount
                    and row.price_list_status == status and row.first_std_price_checked_at):
                continue
            current = frappe.db.get_value(PARENT, row.name, FIELDS[2:], as_dict=True, for_update=True)
            if (not current or current.item_template != row.item_template
                    or number(current.approved_price_sar) != number(row.approved_price_sar)):
                stats["Skipped concurrent update"] += 1
                continue
            if ((number(current.first_std_price_sar) or None) != amount
                    or current.price_list_status != status or not current.first_std_price_checked_at):
                frappe.db.set_value(PARENT, row.name, {
                    "first_std_price_sar": amount or 0,
                    "first_std_price_checked_at": now,
                    "price_list_status": status,
                }, update_modified=False)
                stats["Updated"] += 1
        last = rows[-1].name
    return dict(stats)


def refresh_daily():
    """Framework scheduler runs this reconciliation with the site's maintenance user."""
    if frappe.db.has_column(PARENT, "first_std_price_checked_at"):
        return refresh_records(apply=True)


@frappe.whitelist(methods=["GET"])
def get_recorded_price_match(model_codes):
    """Return only the derived lifecycle status, never Item Price access."""
    import re
    codes = frappe.parse_json(model_codes)
    if (not isinstance(codes, list) or not 1 <= len(codes) <= 50
            or any(not isinstance(code, str) or not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,63}", code)
                   for code in codes) or len(set(codes)) != len(codes)):
        frappe.throw("Supply 1 to 50 distinct exact Product Lifecycle model codes.")
    fields = ["name", "first_std_price_sar", "first_std_price_checked_at", "price_list_status"]
    rows = frappe.get_list(PARENT, filters={"name": ("in", codes)}, fields=fields, limit_page_length=50)
    models = []
    for row in rows:
        if not set(fields).issubset(row) or not row.first_std_price_checked_at:
            # Existing price_list_status might still refer to the old active-price rule.
            continue
        if row.price_list_status not in ("Matched", "Not Matched", "Pending"):
            continue
        models.append({"model_code": row.name, "status": row.price_list_status,
                       "first_std_price_sar": float(row.first_std_price_sar or 0) or None,
                       "checked_at": str(row.first_std_price_checked_at)})
    return {"models": models}
