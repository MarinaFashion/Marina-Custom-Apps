"""Read-only ERP reconciliation for the tracker fields on Product Lifecycle."""

from decimal import Decimal, InvalidOperation

import frappe
from frappe.utils import getdate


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
        if row.reference_doctype == "Purchase Order" and row.reference_name:
            purchase_names.add(row.reference_name)
        if row.reference_doctype == "Purchase Receipt" and row.reference_name:
            receipt_names.add(row.reference_name)

    orders = _documents("Purchase Order", purchase_names)
    receipts = _documents("Purchase Receipt", receipt_names)
    item_code = doc.get("item_template") or doc.model_code
    relevant = {item_code}
    if (orders or receipts or approval) and frappe.has_permission("Item", "read"):
        relevant.update(frappe.get_list("Item", filters={"variant_of": item_code},
                                       pluck="name", limit_page_length=0))

    ordered, received, po_created, receiving = order_totals(orders, receipts, relevant, notes)
    doc.po_created = "Yes" if po_created else "No"
    doc.receiving = "Yes" if receiving else "No"
    doc.qty_purchased = as_text(ordered)
    doc.received_qty = as_text(received)
    approved = number(doc.approved_price_sar) if approval else None
    doc.price_list_status = "Pending"
    if approved is not None and doc.get("item_template"):
        effective = getdate(doc.price_effective_date) if doc.get("price_effective_date") else today
        doc.price_list_status = _price_status(item_code, approved, effective, notes)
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
    receipt_companies = {receipt.company for receipt, _ in accepted_receipts}
    units.update(line.stock_uom for _, line in accepted_receipts)
    if len(active_companies | receipt_companies) > 1 or len(units) > 1:
        notes.append("Mixed companies or stock units. Review totals before combining transactions.")
        return None, None, bool(rows), bool(accepted_receipts)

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
    return ordered, received, bool(rows), bool(accepted_receipts) or (received is not None and received > 0)


def _sum_or_blank(values):
    return sum(values, Decimal(0)) if values and all(value is not None for value in values) else None


def compare_prices(variants, prices, approved):
    candidates = {name: set() for name in variants}
    for row in prices:
        if row.item_code in candidates and row.uom == variants[row.item_code]:
            rate = number(row.price_list_rate)
            if rate is not None:
                candidates[row.item_code].add(rate)
    if not candidates or any(len(rates) != 1 for rates in candidates.values()):
        return "Pending"
    return "Matched" if all(rates == {approved} for rates in candidates.values()) else "Not Matched"


def _price_status(item_code, approved, effective, notes):
    if not (frappe.has_permission("Item", "read") and frappe.has_permission("Item Price", "read")):
        notes.append("ERP price comparison requires Item and Item Price read access.")
        return "Pending"
    variants = {
        row.name: row.stock_uom
        for row in frappe.get_list("Item", filters={"variant_of": item_code, "disabled": 0},
                                   fields=["name", "stock_uom"], limit_page_length=0)
    }
    if not variants:
        return "Pending"
    prices = frappe.get_list(
        "Item Price", fields=["item_code", "price_list_rate", "uom", "valid_from", "valid_upto",
                              "customer", "supplier", "batch_no", "packing_unit"],
        filters={"item_code": ("in", sorted(variants)), "price_list": "Standard Selling",
                 "currency": "SAR", "selling": 1, "buying": 0}, limit_page_length=0,
    )
    valid = [row for row in prices if not any(row.get(k) for k in ("customer", "supplier", "batch_no", "packing_unit"))
             and (not row.get("valid_from") or getdate(row.valid_from) <= effective)
             and (not row.get("valid_upto") or getdate(row.valid_upto) >= effective)]
    status = compare_prices(variants, valid, approved)
    if status == "Pending":
        notes.append("One or more enabled variants have missing or conflicting ERP selling prices.")
    return status
