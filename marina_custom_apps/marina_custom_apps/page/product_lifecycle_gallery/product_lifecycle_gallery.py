"""Permission-filtered card data for Product Lifecycle Gallery."""

import re
from collections import defaultdict

import frappe
from frappe import _
from frappe.model import get_permitted_fields

from ...doctype.product_lifecycle.policy import DEPENDENCIES


LIFECYCLE = "Product Lifecycle"
STAGE = "Product Lifecycle Stage"
PAGE_SIZE = 24
CARD_FIELDS = ("name", "collection", "drop", "item_template", "classification_photo")
MODEL_CODE = re.compile(r"[A-Z0-9][A-Z0-9-]{0,63}")


@frappe.whitelist(methods=["GET"])
def get_cards(code="", collection="", drop="", after=""):
    if not frappe.has_permission(LIFECYCLE, "read"):
        frappe.throw(_("You do not have permission to read Product Lifecycle."), frappe.PermissionError)

    code = (code or "").strip().upper()
    after = (after or "").strip()
    if any(value and not MODEL_CODE.fullmatch(value) for value in (code, after)):
        frappe.throw(_("Use letters, numbers, and hyphens for the model code."))

    permitted = set(get_permitted_fields(LIFECYCLE, permission_type="read"))
    filters = []
    for fieldname, value in (("collection", collection), ("drop", drop)):
        value = (value or "").strip()
        if not value:
            continue
        if fieldname not in permitted:
            frappe.throw(_("You do not have permission to filter by this field."), frappe.PermissionError)
        filters.append([fieldname, "=", value])
    if code:
        filters.append(["name", "like", f"{code}%"])
    if after:
        filters.append(["name", ">", after])

    rows = frappe.get_list(
        LIFECYCLE, filters=filters, fields=[field for field in CARD_FIELDS if field in permitted],
        order_by="name asc", limit_page_length=PAGE_SIZE + 1,
    )
    visible = rows[:PAGE_SIZE]
    if not visible:
        return {"cards": [], "next_after": None}
    photos = _item_photos({row["item_template"] for row in visible if row.get("item_template")})
    stages = _stage_statuses([row["name"] for row in visible])
    return {
        "cards": [
            {
                "name": row["name"], "collection": row.get("collection"), "drop": row.get("drop"),
                "item_photo": photos.get(row.get("item_template")),
                "fallback_photo": row.get("classification_photo"),
                "readiness": _readiness(stages.get(row["name"], {})) if stages is not None else None,
            }
            for row in visible
        ],
        "next_after": visible[-1]["name"] if len(rows) > PAGE_SIZE else None,
    }


def _item_photos(item_names):
    if not item_names or not frappe.has_permission("Item", "read"):
        return {}
    if "image" not in get_permitted_fields("Item", permission_type="read"):
        return {}
    return {
        row["name"]: row.get("image")
        for row in frappe.get_list(
            "Item", filters={"name": ("in", sorted(item_names))},
            fields=["name", "image"], limit_page_length=len(item_names),
        )
    }


def _stage_statuses(names):
    meta = frappe.get_meta(LIFECYCLE)
    table = meta.get_field("stages")
    if not table or (table.permlevel and table.permlevel not in meta.get_permlevel_access(permission_type="read")):
        return None
    if not {"stage", "status"}.issubset(
        get_permitted_fields(STAGE, parenttype=LIFECYCLE, permission_type="read")
    ):
        return None
    # Child rows are scoped to the parents already admitted by the permission-aware list query.
    rows = frappe.get_all(
        STAGE,
        filters={"parent": ("in", names), "parenttype": LIFECYCLE, "parentfield": "stages"},
        fields=["parent", "stage", "status"], limit_page_length=len(names) * len(DEPENDENCIES),
    )
    statuses = defaultdict(dict)
    for row in rows:
        if row["stage"] in DEPENDENCIES:
            statuses[row["parent"]][row["stage"]] = row["status"]
    return statuses


def _readiness(statuses):
    if "Blocked" in statuses.values():
        return _("Blocked")
    if statuses.get("Display") == "Verified":
        return _("Display verified")
    if statuses.get("Distribution") == "Verified":
        return _("Distribution verified")
    if statuses.get("Classification") == "Verified":
        return _("Classification verified")
    if any(status in {"Recorded", "Verified"} for status in statuses.values()):
        return _("In progress")
    return _("No recorded progress")
