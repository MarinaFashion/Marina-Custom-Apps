"""Design Set linking and commercial rollups; component milestones remain independent."""
from collections import defaultdict

import frappe
from frappe.utils import cint, flt

OPPOSITE = {"Uppers": "Bottoms", "Bottoms": "Uppers"}
FINAL_CATEGORY = "Dresses"
FINAL_SUBCATEGORY = "Set"


def _fail(message):
    frappe.throw(frappe._(message))


def _assert_access(doc, access):
    if not frappe.has_permission("Design Code", access, doc=doc):
        frappe.throw(frappe._("Access to both Design Codes is required"), frappe.PermissionError)


def _has_item(design):
    keys = [r.get("production_key") for r in design.get("production_items") or [] if r.get("production_key")]
    codes = [r.get("item_code") for r in design.get("production_items") or [] if r.get("item_code")]
    return bool((keys and frappe.db.exists("Design Item Creation", {"production_key": ["in", keys]}))
                or (codes and frappe.db.exists("Item", {"item_code": ["in", codes]})))


def _lock_existing(names):
    out = {}
    for name in sorted(set(filter(None, names))):
        rows = frappe.db.sql(
            """SELECT name, category, mood_board, part_of_set, set_partner
               FROM `tabDesign Code` WHERE name=%s FOR UPDATE""", (name,), as_dict=True)
        if rows:
            out[name] = rows[0]
    return out


def validate_pair(doc, before):
    old = before.get("set_partner") if before else None
    target = doc.get("set_partner")
    marked = bool(cint(doc.get("part_of_set")))
    if target and not marked:
        _fail("Clear Set Partner when removing Part of Set")
    if marked and doc.category not in OPPOSITE:
        _fail("Only Uppers and Bottoms can be Part of Set")
    if old and target and old != target:
        _fail("Unlink the current Set before choosing another partner")
    if target == doc.name and target:
        _fail("A Design Code cannot be its own Set Partner")
    locked = _lock_existing([doc.name if before else None, old, target])
    if before and (locked.get(doc.name, {}).get("set_partner") or "") != (old or ""):
        _fail("The Set changed in another session. Reload the Design Code.")
    if not (old or target or marked):
        return
    peer = None
    if old or target:
        other = locked.get(old or target)
        if not other:
            _fail("Set Partner no longer exists")
        peer = frappe.get_doc("Design Code", old or target)
        if (old or "") != (target or ""):
            _assert_access(peer, "read")
            _assert_access(peer, "write")
        reciprocal = other.get("set_partner")
        if reciprocal and reciprocal != doc.name:
            _fail("The selected Design Code already belongs to a different Set")
        if old and target and reciprocal != doc.name:
            _fail("The Set link is inconsistent. Reload before changing it.")
        if target and (other.category != OPPOSITE.get(doc.category) or other.mood_board != doc.mood_board):
            _fail("Choose the opposite Fashion Category from the same Mood Board")
        if old and not target and reciprocal != doc.name:
            _fail("The Set link is inconsistent. Reload before unlinking.")
        if old != target and (_has_item(doc) or (before and _has_item(before)) or _has_item(peer)):
            _fail("A Set cannot be linked or unlinked after an ERPNext Item exists")

    if marked and (doc.category == "Bottoms" or not target):
        if doc.get("production_items") or doc.get("production_size_breakdown"):
            _fail("Save the Set link first and keep its only Production Item on the Uppers design")
    if target:
        owner = doc if doc.category == "Uppers" else peer
        member = peer if owner is doc else doc
        if member.get("production_items") or member.get("production_size_breakdown"):
            _fail("The Bottoms design already has production rows. Review them before linking.")
        if len(owner.get("production_items") or []) > 1:
            _fail("A Set can have only one planned Item Code")
        return owner


def sync_pair(doc):
    before = doc.get_doc_before_save()
    old = before.get("set_partner") if before else None
    target = doc.get("set_partner")
    if (old or "") == (target or ""):
        return
    if old:
        frappe.db.set_value("Design Code", old, {"set_partner": None, "part_of_set": 0})
    if target:
        frappe.db.set_value("Design Code", target, {"set_partner": doc.name, "part_of_set": 1})


def require_shared_plan(owner):
    rows = owner.get("production_items") or []
    if (len(rows) != 1 or not owner.production_currency
            or flt(rows[0].unit_cost) <= 0 or cint(owner.production_total_qty) <= 0):
        _fail("Complete the shared Set Item Code, currency, cost and sizes before In Production")


def item_classification(design):
    if not cint(design.get("part_of_set")):
        return None
    if not design.get("set_partner") or design.category != "Uppers":
        _fail("Create the Item from the linked Set production plan")
    peer = frappe.get_doc("Design Code", design.set_partner)
    _assert_access(peer, "read")
    if not cint(peer.get("part_of_set")) or peer.get("set_partner") != design.name or peer.category != "Bottoms" or peer.mood_board != design.mood_board:
        _fail("Complete a valid reciprocal Set before creating an Item")
    return {"category": FINAL_CATEGORY, "subcategory": FINAL_SUBCATEGORY}


@frappe.whitelist()
def overview(design_code):
    doc = frappe.get_doc("Design Code", design_code)
    _assert_access(doc, "read")
    if not cint(doc.get("part_of_set")) or not doc.get("set_partner"):
        return {"complete": False}
    other = frappe.get_doc("Design Code", doc.set_partner)
    if not frappe.has_permission("Design Code", "read", doc=other):
        return {"complete": False}
    if not cint(other.get("part_of_set")) or other.get("set_partner") != doc.name:
        return {"complete": False}
    owner = doc if doc.category == "Uppers" else other
    items = owner.get("production_items") or []
    allocations = owner.get("production_size_breakdown") or []
    return {"complete": True, "owner": owner.name, "currency": owner.production_currency,
            "qty": owner.production_total_qty, "cost": owner.production_total_cost,
            "items": [{"code": row.item_code, "unit_cost": row.unit_cost,
                       "price": row.get("planned_selling_price"), "qty": row.quantity,
                       "sizes": [{"size": s.size, "qty": s.qty} for s in allocations
                                 if s.production_key == row.production_key]} for row in items]}


def product_groups(designs):
    """Group only reciprocal, visible pairs. Return each component once."""
    by_name = {row["name"]: row for row in designs}
    seen = set()
    for row in designs:
        if row["name"] in seen:
            continue
        seen.add(row["name"])
        if not cint(row.get("part_of_set")):
            yield "Single", [row]
            continue
        other = by_name.get(row.get("set_partner"))
        if (other and other["name"] not in seen and cint(other.get("part_of_set"))
                and other.get("set_partner") == row["name"]
                and other.get("category") == OPPOSITE.get(row.get("category"))):
            seen.add(other["name"])
            yield "Set", sorted([row, other], key=lambda x: x["category"] != "Uppers")
        else:
            yield "Incomplete Set", [row]


def commercial_summary(groups):
    lines = defaultdict(lambda: {"products": 0, "qty": 0, "costs": defaultdict(float)})
    incomplete = 0
    for kind, parts in groups:
        if kind == "Incomplete Set":
            incomplete += 1
            continue
        owner = parts[0]
        key = ((FINAL_CATEGORY, FINAL_SUBCATEGORY) if kind == "Set" else
               (owner.get("category") or "", owner.get("subcategory") or ""))
        row = lines[key]
        row["products"] += 1
        row["qty"] += cint(owner.get("production_total_qty"))
        currency = owner.get("production_currency")
        if currency:
            row["costs"][currency] += flt(owner.get("production_total_cost"), 2)
    return [{"category": category, "subcategory": subcategory, "products": row["products"],
             "qty": row["qty"], "costs": {c: flt(v, 2) for c, v in sorted(row["costs"].items())}}
            for (category, subcategory), row in sorted(lines.items())], incomplete


def pack_grid(groups, width=8, height=3):
    """Pack contiguous cards; never split a Set across a row or a page."""
    pages, grid, line, used = [], [], [], 0
    for kind, parts in groups:
        if used + len(parts) > width:
            grid.append(line)
            line, used = [], 0
        if len(grid) == height:
            pages.append(grid)
            grid = []
        line.append({"kind": kind, "parts": parts})
        used += len(parts)
    if line:
        grid.append(line)
    if grid:
        pages.append(grid)
    return pages
