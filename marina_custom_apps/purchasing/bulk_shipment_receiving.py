"""Marina Bulk Shipment Receiving.

Excel quantities are in Stock UOM. Preview never writes data; draft construction
uses ERPNext's standard Purchase Order -> Purchase Receipt mapper.
"""
from decimal import Decimal, InvalidOperation
from collections import defaultdict
from math import isfinite

import frappe
from frappe import _
from frappe.utils import flt

MAX_LINES = 1500
BATCH_SIZE = 250
EPS = 0.000001


def _parse(text):
    text = (text or "").strip()
    if not text:
        frappe.throw(_("Paste Item Code and Received Qty rows first."))
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        frappe.throw(_("Maximum {0} pasted rows.").format(MAX_LINES))
    result, errors = {}, []
    for index, raw in enumerate(lines, 1):
        columns = raw.split("\t") if "\t" in raw else raw.split(",")
        columns = [column.strip() for column in columns]
        if len(columns) != 2:
            errors.append({"row": index, "message": "Expected two columns: Item Code and Qty"})
            continue
        code, amount = columns
        if index == 1 and code.lower() in ("item code", "item_code", "variant", "variant code") and amount.lower() in ("qty", "quantity", "received qty", "received quantity"):
            continue
        if not code or len(code) > 140:
            errors.append({"row": index, "message": "Missing or invalid Item Code"})
            continue
        try:
            qty = Decimal(amount)
            if not qty.is_finite() or qty < 0:
                raise InvalidOperation()
        except (InvalidOperation, ValueError):
            errors.append({"row": index, "item_code": code, "message": "Quantity must be non-negative"})
            continue
        if qty:
            result[code] = result.get(code, Decimal(0)) + qty
    return result, errors


def _chunks(values):
    values = list(values)
    for start in range(0, len(values), BATCH_SIZE):
        yield values[start:start + BATCH_SIZE]


def _document_lines(doctype, supplier, company, codes, parent_fields, child_fields):
    """Bulk lookup by exact item codes; only use lines of readable submitted parents.

    Fetch relevant child rows first to avoid scanning every order/receipt of a
    large supplier. No per-variant calls or fixed result truncation.
    """
    for group in _chunks(codes):
        lines = frappe.get_all(
            doctype + " Item",
            filters={"item_code": ["in", group]},
            fields=child_fields, limit_page_length=0,
        )
        by_parent = defaultdict(list)
        for line in lines:
            by_parent[line.parent].append(line)
        for names in _chunks(by_parent):
            parents = frappe.get_list(
                doctype,
                filters={"name": ["in", names], "docstatus": 1,
                         "supplier": supplier, "company": company},
                fields=parent_fields, limit_page_length=0,
            )
            for parent in parents:
                for line in by_parent[parent.name]:
                    yield parent, line


def _lookup(supplier, company, codes):
    if not supplier or not company:
        frappe.throw(_("Select Supplier and Company first."))
    if not frappe.has_permission("Purchase Receipt", "create"):
        frappe.throw(_("Permission denied for Purchase Receipt."), frappe.PermissionError)
    if not all(frappe.has_permission(dt, "read") for dt in ("Purchase Order", "Purchase Receipt")):
        frappe.throw(_("Read access to Purchase Orders and Purchase Receipts is required."), frappe.PermissionError)
    if not codes:
        return {}, {}, {}

    items = frappe.get_list(
        "Item", filters={"name": ["in", list(codes)]},
        fields=["name", "variant_of"], limit_page_length=0,
    )
    templates = {item.name: item.variant_of for item in items}
    matches = defaultdict(list)
    history = defaultdict(lambda: {"po_qty": 0.0, "previous_received": 0.0,
                                   "historical_po": None, "price_key": None})
    for po, item in _document_lines(
        "Purchase Order", supplier, company, templates,
        ["name", "title", "status", "currency", "transaction_date", "creation"],
        ["name", "parent", "idx", "item_code", "qty", "received_qty",
         "conversion_factor", "uom", "stock_uom", "rate"],
    ):
        factor = flt(item.conversion_factor)
        if factor <= 0:
            frappe.throw(_("Invalid PO conversion factor for {0} in {1}.").format(item.item_code, po.name))
        rec = history[item.item_code]
        ordered = flt(item.qty) * factor
        rec["po_qty"] += ordered
        # The most recent submitted order defines the contracted rate.
        # Use stock-unit rate for unlinked stock-UOM receipts.
        key = (str(po.transaction_date), str(po.creation), po.name, item.idx or 0, item.name)
        if rec["price_key"] is None or key > rec["price_key"]:
            rec["price_key"] = key
            rec["historical_po"] = {
                "po": po.name, "po_item": item.name, "po_title": po.title,
                "status": po.status, "currency": po.currency,
                "rate": flt(item.rate) / factor if item.rate is not None else None,
            }
        outstanding = (flt(item.qty) - flt(item.received_qty)) * factor
        template = templates.get(item.item_code)
        # Historical records are NOT candidates for ERPNext's PO mapper.
        if (not template or po.title != template or
                po.status in ("Closed", "Cancelled", "Completed", "On Hold") or outstanding <= EPS):
            continue
        matches[item.item_code].append({
            "po": po.name, "po_title": po.title, "po_item": item.name,
            "currency": po.currency, "po_qty": ordered, "already_received_qty": flt(item.received_qty) * factor,
            "outstanding_qty": outstanding,
            "conversion_factor": factor, "uom": item.uom, "stock_uom": item.stock_uom,
        })

    # Same net accepted quantity basis as the PO Receipt Variance report.
    # Include unlinked receipts, subtract returns, exclude drafts/cancellations.
    for pr, item in _document_lines(
        "Purchase Receipt", supplier, company, templates,
        ["name", "is_return"],
        ["parent", "item_code", "qty", "conversion_factor"],
    ):
        quantity = flt(item.qty) * flt(item.conversion_factor)
        history[item.item_code]["previous_received"] += -abs(quantity) if pr.is_return else quantity
    return matches, templates, history


def _evaluate(text, supplier, company, currency=None):
    quantities, errors = _parse(text)
    matches, templates, history = _lookup(supplier, company, quantities.keys())
    result = []
    for code, quantity in quantities.items():
        candidates = matches.get(code, [])
        qty = float(quantity)
        template = templates.get(code)
        rec = history.get(code, {})
        old_po = rec.get("historical_po")
        row = {
            "item_code": code, "template": template, "receipt_qty": qty,
            "qty": qty, "candidates": candidates, "historical_po": old_po,
            "po_qty": rec.get("po_qty", 0),
            "previous_received": rec.get("previous_received", 0),
            "outstanding_qty": sum(c["outstanding_qty"] for c in candidates),
            "po_title": old_po["po_title"] if old_po else template,
            "requires_rate": not old_po,
        }
        # Cumulative variance is commercial history, not the outstanding balance
        # of the specific open PO line that ERPNext will receive against.
        if code in templates:
            row["variance"] = round(row["previous_received"] + qty - row["po_qty"], 6)
        if code not in templates:
            row.update({"status": "Invalid Item", "message": "Item Code does not exist or is not accessible in ERPNext"})
        elif not candidates:
            if old_po and currency and old_po["currency"] != currency:
                row.update({"status": "Currency Mismatch",
                            "message": "Historical PO currency differs from the Purchase Receipt currency."})
            elif old_po and (old_po["rate"] is None or not isfinite(old_po["rate"]) or old_po["rate"] < 0):
                row.update({"status": "Invalid PO Rate", "message": "Historical PO has an invalid purchase rate."})
            else:
                row.update({"status": "No Available PO",
                            "message": "Historical PO rate will be used without linking the receipt."
                            if old_po else "No previous submitted PO; enter the purchase rate."})
        elif len(candidates) > 1:
            row.update({"status": "Ambiguous", "message": "Multiple open PO lines match this variant/template"})
        else:
            row["po_title"] = candidates[0]["po_title"]
            if currency and candidates[0].get("currency") != currency:
                row.update({"status": "Currency Mismatch",
                            "message": "Open PO currency differs from the Purchase Receipt currency."})
            else:
                # Do not auto-approve an open PO mismatch merely because the
                # cumulative variance happens to be zero (e.g. unlinked receipts).
                po_balance_variance = round(qty - row["outstanding_qty"], 6)
                row["status"] = (
                    "Variance" if abs(row["variance"]) > EPS or abs(po_balance_variance) > EPS
                    else "Matched"
                )
                if abs(row["variance"]) <= EPS and abs(po_balance_variance) > EPS:
                    row["message"] = "Cumulative variance is zero, but the receipt differs from the open PO balance."
        result.append(row)
    return result, errors


@frappe.whitelist()
def preview(text, supplier, company, currency=None):
    rows, errors = _evaluate(text, supplier, company, currency)
    return {"rows": rows, "errors": errors, "total": len(rows),
            "matched": sum(row["status"] in ("Matched", "Variance") for row in rows)}


def _decisions(value):
    decisions = frappe.parse_json(value) if isinstance(value, str) else value
    if not isinstance(decisions, list) or len(decisions) > MAX_LINES:
        frappe.throw(_("Reviewed row decisions are required."))
    output = {}
    for row in decisions:
        if not isinstance(row, dict):
            frappe.throw(_("Invalid review decision."))
        code, action = row.get("item_code"), row.get("decision")
        if not isinstance(code, str) or code in output or action not in ("Accept", "Reject", "Receive Without PO"):
            frappe.throw(_("Duplicate or invalid review decision."))
        output[code] = row
    return output


@frappe.whitelist()
def build_draft(text, supplier, company, decisions=None, currency=None, conversion_rate=None, warehouse=None):
    """Re-evaluate authoritative data, apply approvals, return an unsaved receipt."""
    if decisions is None:
        frappe.throw(_("Outdated Bulk Shipment Receiving screen. Refresh the browser and use Preview Match again before loading."))
    rows, errors = _evaluate(text, supplier, company, currency)
    if errors or not rows:
        frappe.throw(_("Resolve invalid input rows before loading."))
    review = _decisions(decisions)
    if set(review) != {r["item_code"] for r in rows}:
        frappe.throw(_("Review decisions do not cover the current pasted items. Preview again."))

    # The header is authoritative for every line, including mapped PO items.
    warehouse_doc = frappe.db.get_value("Warehouse", warehouse, ["company", "is_group", "disabled"], as_dict=True) if warehouse else None
    if not warehouse_doc or warehouse_doc.company != company or warehouse_doc.is_group or warehouse_doc.disabled:
        frappe.throw(_("Select a valid, enabled, non-group Set Warehouse on the Purchase Receipt for {0}.").format(company))
    if not frappe.has_permission("Warehouse", "read", warehouse):
        frappe.throw(_("No read permission for warehouse {0}.").format(warehouse), frappe.PermissionError)

    linked, unlinked = [], []
    for row in rows:
        approval = review[row["item_code"]]
        action = approval["decision"]
        if action == "Reject":
            continue
        if action == "Receive Without PO":
            if row["status"] != "No Available PO":
                frappe.throw(_("Item {0} has a PO candidate or invalid history. "
                               "Re-preview before using Receive Without PO.").format(row["item_code"]))
            old_po = row.get("historical_po")
            if old_po:
                if old_po["currency"] != currency:
                    frappe.throw(_("Historical PO currency for {0} differs from the receipt currency.").format(row["item_code"]))
                rate = old_po["rate"]
                if rate is None or not isfinite(rate) or rate < 0:
                    frappe.throw(_("Invalid historical PO rate for {0}.").format(row["item_code"]))
            else:
                try:
                    rate = Decimal(str(approval.get("rate")))
                except (InvalidOperation, TypeError, ValueError):
                    frappe.throw(_("Enter a valid purchase rate for {0}.").format(row["item_code"]))
                if not rate.is_finite() or rate <= 0:
                    frappe.throw(_("Purchase rate for {0} must be greater than zero.").format(row["item_code"]))
            if not frappe.has_permission("Item", "read", row["item_code"]):
                frappe.throw(_("No Item read permission for {0}.").format(row["item_code"]),
                             frappe.PermissionError)
            item_doc = frappe.get_doc("Item", row["item_code"])
            if item_doc.disabled or not item_doc.is_stock_item:
                frappe.throw(_("Item {0} must be an enabled stock item.").format(row["item_code"]))
            if not item_doc.stock_uom:
                frappe.throw(_("Stock UOM missing for {0}.").format(row["item_code"]))
            unlinked.append((row, item_doc, float(rate), warehouse))
            continue
        if row["status"] not in ("Matched", "Variance"):
            frappe.throw(_("Item {0} cannot be accepted: {1}").format(row["item_code"], row["status"]))
        candidate = row["candidates"][0]
        if approval.get("po_item") != candidate["po_item"]:
            frappe.throw(_("PO match changed for {0}. Preview again.").format(row["item_code"]))
        linked.append(row)

    if not linked and not unlinked:
        frappe.throw(_("Select at least one item for inclusion."))

    # Do not silently substitute a guessed supplier currency or live FX rate.
    # The UI must pass its current document currency. Never silently mix currencies.
    if not currency:
        frappe.throw(_("Purchase Receipt currency is required."))
    if not frappe.db.exists("Currency", currency):
        frappe.throw(_("Invalid Purchase Receipt currency {0}.").format(currency))
    try:
        conversion_rate = flt(conversion_rate or 0)
    except (TypeError, ValueError):
        conversion_rate = 0
    base_currency = frappe.get_cached_value("Company", company, "default_currency")
    if currency == base_currency:
        conversion_rate = 1
    elif not isfinite(conversion_rate) or conversion_rate <= 0:
        frappe.throw(_("Set a valid Purchase Receipt conversion rate for {0}.").format(currency))

    target = None
    if linked:
        from erpnext.buying.doctype.purchase_order.purchase_order import make_purchase_receipt
        desired = {r["candidates"][0]["po_item"]: r for r in linked}
        po_names = sorted({r["candidates"][0]["po"] for r in linked})
        parents = frappe.get_list(
            "Purchase Order",
            filters={"name": ["in", po_names], "docstatus": 1,
                     "supplier": supplier, "company": company},
            fields=["name", "currency"], limit_page_length=len(po_names),
        )
        if len(parents) != len(po_names):
            frappe.throw(_("A Purchase Order is no longer available. Preview again."))
        if len({po.currency for po in parents}) != 1:
            frappe.throw(_("Mixed PO currencies are not supported in one Purchase Receipt."))
        if currency != parents[0].currency:
            frappe.throw(_("Receipt currency ({0}) differs from PO currency ({1}).").format(
                currency, parents[0].currency))
        for po in po_names:
            selected = [ref for ref, row in desired.items() if row["candidates"][0]["po"] == po]
            target = make_purchase_receipt(po, target_doc=target, args={"filtered_children": selected})
        if not target:
            frappe.throw(_("No eligible Purchase Order lines found."))
        # Use the receiving document's exchange rate for this shipment;
        # the contractual PO rate stays unchanged in transaction currency.
        target.conversion_rate = conversion_rate

        mapped, seen = [], set()
        for item in target.items:
            ref = item.get("purchase_order_item")
            if ref not in desired:
                continue
            if ref in seen:
                frappe.throw(_("Duplicate mapped PO line: {0}").format(ref))
            seen.add(ref)
            row = desired[ref]
            factor = flt(item.conversion_factor)
            if factor <= 0:
                frappe.throw(_("Invalid conversion factor for {0}.").format(item.item_code))
            item.warehouse = warehouse
            item.qty = row["receipt_qty"] / factor
            item.received_qty = item.qty
            item.stock_qty = row["receipt_qty"]
            item.amount = flt(item.qty) * flt(item.rate)
            item.base_rate = flt(item.rate) * conversion_rate
            item.base_amount = flt(item.amount) * conversion_rate
            mapped.append(item)
        if set(desired) != seen:
            frappe.throw(_("ERPNext could not map every accepted PO line. No document saved."))
        target.set("items", mapped)
    else:
        target = frappe.new_doc("Purchase Receipt")
        target.company = company
        target.supplier = supplier
        target.currency = currency
        target.conversion_rate = conversion_rate

    for row, doc, rate, warehouse in unlinked:
        # Deliberately no purchase_order / purchase_order_item link.
        # A completed or closed PO is NEVER reopened or over-received through this path.
        target.append("items", {
            "item_code": doc.name,
            "item_name": doc.item_name,
            "description": doc.description or doc.item_name,
            "qty": row["receipt_qty"],
            "received_qty": row["receipt_qty"],
            "stock_qty": row["receipt_qty"],
            "uom": doc.stock_uom,
            "stock_uom": doc.stock_uom,
            "conversion_factor": 1,
            "rate": rate,
            "price_list_rate": rate,
            "base_price_list_rate": rate * conversion_rate,
            "discount_percentage": 0,
            "discount_amount": 0,
            "amount": row["receipt_qty"] * rate,
            "base_rate": rate * conversion_rate,
            "base_amount": row["receipt_qty"] * rate * conversion_rate,
            "warehouse": warehouse,
            "purchase_order": None,
            "purchase_order_item": None,
        })
    target.company = company
    target.supplier = supplier
    target.set_warehouse = warehouse
    return target.as_dict()


