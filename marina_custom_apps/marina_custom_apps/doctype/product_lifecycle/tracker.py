"""Read-only ERP reconciliation for the tracker fields on Product Lifecycle."""

from collections import defaultdict
import re

from decimal import Decimal, InvalidOperation

import frappe
from frappe.utils import getdate

from .policy import RETIRED_STAGES


def number(value):
    if value is None or value == "":
        return None
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        return None
    return result if result.is_finite() else None


def as_text(value):
    return format(value.normalize(), "f") if value is not None else None


def total_value(approved, suggested, received, ordered):
    price = approved if approved is not None and approved > 0 else suggested
    qty = received if received is not None else ordered
    return price * qty if price is not None and qty is not None else None


def refresh_tracker(doc, approval, today):
    notes = []
    purchase_names = {doc.get("purchase_order")} if doc.get("purchase_order") else set()
    receipt_names = set()
    for row in doc.evidence or []:
        if row.stage in RETIRED_STAGES:
            continue
        if row.reference_doctype == "Purchase Order" and row.reference_name:
            purchase_names.add(row.reference_name)
        if row.reference_doctype == "Purchase Receipt" and row.reference_name:
            receipt_names.add(row.reference_name)

    orders = _documents("Purchase Order", purchase_names)
    receipts = _documents("Purchase Receipt", receipt_names)
    item_code = doc.get("item_template") or doc.model_code
    relevant = {item_code}
    item_scope_readable = not doc.get("item_template")
    if (doc.get("item_template") or orders or receipts or approval) and frappe.has_permission("Item", "read"):
        filters = {"variant_of": item_code}
        try:
            variants = frappe.get_list("Item", filters=filters, pluck="name", limit_page_length=0)
            relevant.update(variants)
            item_scope_readable = len(variants) == frappe.db.count("Item", filters=filters)
        except frappe.PermissionError:
            pass

    ordered, received, po_created, receiving = order_totals(orders, receipts, relevant, notes)
    doc.po_created = "Yes" if po_created else "No"
    if not receiving and item_scope_readable and doc.get("item_template"):
        receiving = has_submitted_positive_receipt(relevant)
    if receiving:
        doc.receiving = "Yes"
    elif item_scope_readable and receiving is False:
        doc.receiving = "No"
    else:
        notes.append("Current receipt readiness could not be checked with this user's ERP read access.")
    doc.qty_purchased = as_text(ordered)
    doc.received_qty = as_text(received)
    approved = number(doc.approved_price_sar) if approval else None
    result = reconcile_selling_prices([doc], today)[doc.model_code]
    doc.price_list_status = result["status"]
    if result["status"] != "Matched":
        notes.append(result["detail"])
    doc.total_value_sar = as_text(total_value(approved, number(doc.get("proposed_price_sar")), received, ordered))
    doc.tracker_reconciliation = "\n".join(notes) or None


def _documents(doctype, names):
    documents = []
    for name in sorted(names):
        doc = frappe.get_doc(doctype, name)
        doc.check_permission("read")
        if doc.docstatus == 1 and not doc.get("is_return"):
            documents.append(doc)
    return documents


def order_totals(orders, receipts, relevant, notes):
    rows = []
    active_orders = set()
    active_companies = set()
    units = set()
    for order in orders:
        matching = [line for line in order.items if line.item_code in relevant]
        if not matching:
            notes.append(f"PO {order.name} has no line for this model.")
            continue
        rows.extend(matching)
        active_orders.add(order.name)
        active_companies.add(order.company)
        units.update(line.stock_uom for line in matching)

    receipt_lines = [(receipt, line) for receipt in receipts for line in receipt.items
                     if line.item_code in relevant]
    accepted_receipts = [
        (receipt, line) for receipt, line in receipt_lines
        if not active_orders or line.get("purchase_order") in active_orders
    ]
    if len(receipt_lines) != len(accepted_receipts):
        notes.append("Some linked receipt lines do not reference a selected submitted PO.")
    positive_receipt = any((number(line.get("stock_qty")) or 0) > 0 for _, line in receipt_lines)
    receipt_companies = {receipt.company for receipt, _ in accepted_receipts}
    units.update(line.stock_uom for _, line in accepted_receipts)
    if len(active_companies | receipt_companies) > 1 or len(units) > 1:
        notes.append("Mixed companies or stock units. Review totals before combining transactions.")
        return None, None, bool(rows), positive_receipt

    ordered = _sum_or_blank([number(line.stock_qty) for line in rows])
    # PO received_qty already includes actual receipts/returns. Never add the PR rows again.
    received_parts = []
    for line in rows:
        qty, factor = number(line.get("received_qty")), number(line.get("conversion_factor"))
        received_parts.append(qty * factor if qty is not None and factor is not None and factor > 0 else None)
    received = _sum_or_blank(received_parts)
    if not rows and accepted_receipts:
        received = _sum_or_blank([number(line.stock_qty) for _, line in accepted_receipts])
        notes.append("Received quantity covers only the linked receipts. No submitted PO supplies a net total.")
    if len(active_orders) > 1:
        notes.append("Totals include multiple submitted POs. Check amendments and order scope.")
    if rows and (ordered is None or received is None):
        notes.append("PO quantities or stock-unit conversions are incomplete.")
    return ordered, received, bool(rows), positive_receipt


def has_submitted_positive_receipt(item_codes):
    """Find actual receipt existence without adding any line to tracker quantities."""
    if not frappe.has_permission("Purchase Receipt", "read"):
        return None
    try:
        return bool(frappe.get_list(
            "Purchase Receipt",
            filters=[
                ["Purchase Receipt", "docstatus", "=", 1],
                ["Purchase Receipt", "is_return", "=", 0],
                ["Purchase Receipt Item", "item_code", "in", sorted(item_codes)],
                ["Purchase Receipt Item", "stock_qty", ">", 0],
            ],
            pluck="name", limit_page_length=1,
        ))
    except frappe.PermissionError:
        return None


def _sum_or_blank(values):
    return sum(values, Decimal(0)) if values and all(value is not None for value in values) else None


MAX_MODELS = 50
MAX_ROWS = 5000
PRICE_FIELDS = [
    "name", "item_code", "price_list_rate", "uom", "valid_from", "valid_upto",
    "customer", "supplier", "batch_no", "packing_unit",
]


def _pending(detail):
    return {"status": "Pending", "detail": detail, "evidence": []}


def compare_prices(variants, prices, approved):
    return _price_result(variants, prices, approved)["status"]


def _price_result(variants, prices, approved):
    if not variants:
        return _pending("No enabled variants were found for the exact Item Template.")
    if not approved or approved <= 0:
        return _pending("An approved SAR price is required.")
    candidates = {code: [] for code in variants}
    for row in prices:
        if row.item_code in candidates and variants[row.item_code] and row.uom == variants[row.item_code]:
            candidates[row.item_code].append(row)
    missing = sum(not rows for rows in candidates.values())
    overlapping = sum(len(rows) > 1 for rows in candidates.values())
    invalid = sum(
        len(rows) == 1 and not (number(rows[0].price_list_rate) or 0) > 0
        for rows in candidates.values()
    )
    if missing or overlapping or invalid:
        return _pending(
            f"Active variant prices: {missing} missing, {overlapping} overlapping, {invalid} invalid."
        )
    evidence = [{"item_code": code, "item_price": rows[0].get("name")}
                for code, rows in sorted(candidates.items())]
    differences = sum(number(rows[0].price_list_rate) != approved for rows in candidates.values())
    if differences:
        return {"status": "Not Matched", "detail": f"{differences} active variant price(s) differ from the approved price.",
                "evidence": evidence}
    return {"status": "Matched", "detail": f"All {len(variants)} active variant prices match the approved price.",
            "evidence": evidence}


def _complete_rows(doctype, filters, fields):
    rows = frappe.get_list(doctype, filters=filters, fields=fields, limit_page_length=MAX_ROWS + 1)
    # An unreadable or partial price roster cannot prove uniqueness or full coverage.
    if len(rows) > MAX_ROWS or len(rows) != frappe.db.count(doctype, filters=filters):
        raise frappe.PermissionError
    if any(not set(fields).issubset(row) for row in rows):
        raise frappe.PermissionError
    return rows


def _recorded_price_result(variants, prices, approved, today, expected_start):
    """Select one recorded price schedule without treating it as active today."""
    today = getdate(today)
    rows = [row for row in prices if row.item_code in variants and row.uom == variants[row.item_code]]
    def valid_on(row, date):
        return ((not row.valid_from or getdate(row.valid_from) <= date)
                and (not row.valid_upto or getdate(row.valid_upto) >= date))

    active = _price_result(variants, [row for row in rows if valid_on(row, today)], approved)
    if expected_start:
        start = getdate(expected_start)
        selected = [row for row in rows
                    if row.valid_from and getdate(row.valid_from) == start and valid_on(row, start)]
    elif active["status"] == "Matched":
        return {**active, "active_status": active["status"], "match_basis": "Active"}
    else:
        future = {getdate(row.valid_from) for row in rows
                  if row.valid_from and getdate(row.valid_from) > today
                  and valid_on(row, getdate(row.valid_from))}
        if not future:
            return {**active, "active_status": active["status"], "match_basis": "Active"}
        if len(future) != 1:
            return {**_pending("More than one future price schedule exists. Confirm the intended start date."),
                    "active_status": active["status"], "match_basis": "Unresolved"}
        start = next(iter(future))
        selected = [row for row in rows
                    if row.valid_from and getdate(row.valid_from) == start and valid_on(row, start)]

    result = _price_result(variants, selected, approved)
    result["detail"] = f"Recorded price schedule starting {start.isoformat()}. " + result["detail"]
    return {**result, "active_status": active["status"], "match_basis": "Recorded schedule",
            "recorded_valid_from": start.isoformat()}


def reconcile_selling_prices(docs, today):
    """Compare recorded selling prices and separately report today’s active-price match."""
    results = {}
    eligible = {}
    for doc in docs:
        approved = number(doc.get("approved_price_sar"))
        if not approved or approved <= 0:
            results[doc.model_code] = _pending("A readable positive approved SAR price is required.")
        elif not doc.get("item_template"):
            results[doc.model_code] = _pending("Link the exact ERP Item Template to check its prices.")
        else:
            eligible[doc.model_code] = (doc.item_template, approved, doc.get("price_effective_date"))
    if not eligible:
        return results

    try:
        if not (frappe.has_permission("Item", "read") and frappe.has_permission("Item Price", "read")):
            raise frappe.PermissionError
        templates = sorted({template for template, _, _ in eligible.values()})
        item_templates = {
            row.name: row.item_code for row in _complete_rows(
                "Item", {"name": ("in", templates), "has_variants": 1, "disabled": 0},
                ["name", "item_code"],
            )
        }
        variants = defaultdict(dict)
        for row in _complete_rows(
            "Item", {"variant_of": ("in", templates), "disabled": 0},
            ["name", "variant_of", "stock_uom"],
        ):
            variants[row.variant_of][row.name] = row.stock_uom
        codes = sorted(code for rows in variants.values() for code in rows)
        prices = defaultdict(list)
        if codes:
            rows = _complete_rows(
                "Item Price",
                {"item_code": ("in", codes), "price_list": "Standard Selling",
                 "currency": "SAR", "selling": 1, "buying": 0},
                PRICE_FIELDS,
            )
            for row in rows:
                if not any(row.get(key) for key in ("customer", "supplier", "batch_no", "packing_unit")):
                    prices[row.item_code].append(row)
    except frappe.PermissionError:
        results.update({code: _pending("The full ERP Item and Item Price scope could not be verified.")
                        for code in eligible})
        return results

    for code, (template, approved, expected_start) in eligible.items():
        if item_templates.get(template) != code:
            results[code] = _pending("The linked Item Template does not match this enabled model.")
            continue
        rows = variants[template]
        results[code] = _recorded_price_result(
            rows, (price for item in rows for price in prices[item]), approved, today, expected_start,
        )
    return results


@frappe.whitelist(methods=["GET"])
def get_selling_price_readiness(model_codes):
    """Return recorded and active ERP price checks for up to 50 exact models."""
    codes = frappe.parse_json(model_codes)
    if (not isinstance(codes, list) or not 1 <= len(codes) <= MAX_MODELS
        or any(not isinstance(code, str) or not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,63}", code)
               for code in codes) or len(set(codes)) != len(codes)):
        frappe.throw("Supply 1 to 50 distinct exact Product Lifecycle model codes.")
    docs = frappe.get_list(
        "Product Lifecycle", filters={"name": ("in", codes)},
        fields=["name", "model_code", "item_template", "approved_price_sar", "price_effective_date"],
        limit_page_length=MAX_MODELS,
    )
    today = getdate()
    results = reconcile_selling_prices(docs, today)
    return {"as_of": today.isoformat(),
            "models": [{"model_code": code, **results[code]} for code in codes if code in results]}
