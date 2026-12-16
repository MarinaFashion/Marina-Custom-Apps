"""Controlled Mood Board changes; keep the design's operational records intact."""
from html import escape

import frappe
from frappe.utils import cint, get_datetime

from marina_custom_apps.design_management.security.role_access import can_action

ACTION = "Move Design to Mood Board"
PLANNING_FIELDS = ("year", "season", "collection", "drop", "display_date")
OPPOSITE = {"Uppers": "Bottoms", "Bottoms": "Uppers"}


def _allowed(doc):
    return bool(can_action(ACTION) and doc.has_permission("read")
                and doc.has_permission("write"))


@frappe.whitelist(methods=["GET", "POST"])
def can_move(design_code):
    if not can_action(ACTION):
        return False
    return _allowed(frappe.get_doc("Design Code", design_code))


def _validate_group(designs, source):
    if any(doc.mood_board != source or cint(doc.docstatus) != 0 for doc in designs):
        frappe.throw("Every design must still be active on the same source Mood Board")
    if len(designs) == 1:
        one = designs[0]
        if cint(one.part_of_set) or one.set_partner:
            frappe.throw("Complete the linked set before moving it")
    elif len(designs) == 2:
        a, b = designs
        if not (cint(a.part_of_set) and cint(b.part_of_set)
                and a.set_partner == b.name and b.set_partner == a.name
                and OPPOSITE.get(a.category) == b.category):
            frappe.throw("The linked set is incomplete or inconsistent")
    else:
        frappe.throw("Invalid design group")


def _planning_matches(doc, board):
    return all(str(doc.get(field) or "") == str(board.get(field) or "")
               for field in PLANNING_FIELDS)


def _validate_dependencies(doc):
    # Until board-scoped evidence can be retained across boards, these moves
    # fail closed. A plan is never recreated and approved costs are not moved.
    if (not cint(doc.get("tech_pack_not_required"))
            and (doc.get("designer") or frappe.db.exists(
                "Design Milestone Plan Entry", {"design_code": doc.name}))):
        frappe.throw("A design that uses the Mood Board Tech Pack cannot be moved by this action")
    if frappe.db.exists("Design Cost Breakdown", {"design_code": doc.name}):
        frappe.throw("A design with a Cost Breakdown cannot be moved by this action")
    if frappe.db.sql(
        """SELECT 1 FROM `tabDesign Document Assignment` a
        INNER JOIN `tabDesign Document` d ON d.name=a.parent
        WHERE a.parenttype='Design Document' AND a.design_code=%s
          AND COALESCE(d.tech_pack_mood_board, '') <> '' LIMIT 1""",
        (doc.name,),
    ):
        frappe.throw("A Design Document already links this design to a Mood Board Tech Pack")


@frappe.whitelist(methods=["POST"])
def move(design_code, target_board, expected_source, expected_modified, reason):
    if not can_action(ACTION):
        frappe.throw("Missing Design Action: " + ACTION, frappe.PermissionError)
    if not all(isinstance(v, str) and v.strip() for v in (
            design_code, target_board, expected_source, expected_modified, reason)):
        frappe.throw("Select a destination and enter a reason")
    reason = reason.strip()
    if len(reason) > 500:
        frappe.throw("Reason must be at most 500 characters")
    if target_board == expected_source:
        frappe.throw("Select a different Mood Board")

    initial = frappe.get_doc("Design Code", design_code)
    if not _allowed(initial):
        frappe.throw("Cannot move this Design Code", frappe.PermissionError)
    if initial.mood_board != expected_source:
        frappe.throw("The design changed. Reload it before moving")

    # Lock both parents first, in a fixed order, against concurrent board saves.
    boards = {}
    for name in sorted({expected_source, target_board}):
        boards[name] = frappe.get_doc("Mood Board", name, for_update=True)
        boards[name].check_permission("read")
    target = boards[target_board]
    if cint(target.docstatus) == 2:
        frappe.throw("Cannot move to a cancelled Mood Board")

    names = sorted({initial.name, initial.set_partner} - {None, ""})
    locked = {name: frappe.get_doc("Design Code", name, for_update=True)
              for name in names}
    current = locked[design_code]
    if (get_datetime(current.modified) != get_datetime(expected_modified)
            or current.set_partner != initial.set_partner):
        frappe.throw("The design changed. Reload it before moving")
    designs = list(locked.values())
    if not all(_allowed(doc) for doc in designs):
        frappe.throw("Move permission is required for both set components",
                     frappe.PermissionError)
    _validate_group(designs, expected_source)

    for doc in designs:
        if not _planning_matches(doc, target):
            frappe.throw("The destination must match this design's Year, Season, Collection, Drop and Display Date")
        _validate_dependencies(doc)

    # All validation precedes the first write. The normal Frappe POST
    # transaction rolls back the whole move and audit if any write fails.
    summary = "Mood Board moved from {} to {}. Reason: {}".format(
        escape(expected_source), escape(target_board), escape(reason))
    for doc in designs:
        # Do not run ordinary save hooks: no team, custody, milestone, or
        # shared-plan synchronization should happen for this operation.
        frappe.db.set_value("Design Code", doc.name, {
            "mood_board": target_board, "planning_pinned_after_board_move": 1,
        })
        doc.add_comment("Info", summary)
    return {"mood_board": target_board, "moved": names}
