"""Read-only Item Card status projection for Product Lifecycle display readiness."""

import frappe

# Exact stored v15 values and proposed aliases. Item metadata is managed separately.
STATUS_ALIASES = {
    "1- Ordered Not Received": "1- Ordered – Not Received",
    "2- Received Not Dispatched": "2- Received – Not Dispatched",
    "3- Dispatched Not Displayed": "3- Dispatched – Awaiting Display",
    "5- In Display-Always": "5- In Display – Always",
    "6- In Display - Discounted": "6- In Display – Discounted",
    "8- Backroom- Permanent": "8- Backroom – Permanent",
}
TRACKING = {
    "1- Ordered – Not Received": ("Awaiting receipt", True),
    "2- Received – Not Dispatched": ("Awaiting dispatch", True),
    "3- Dispatched – Awaiting Display": ("Awaiting display", True),
    "4- In Display": ("In display", False),
    "5- In Display – Always": ("In display", False),
    "6- In Display – Discounted": ("In display", False),
    "7- Backroom – Temporary": ("Temporary backroom", True),
    "8- Backroom – Permanent": ("Permanent backroom", False),
    "9- Cancelled": ("Cancelled", False),
    "10- Damaged": ("Damaged", False),
}


def project_item_display(status, *, linked=True, readable=False):
    value = STATUS_ALIASES.get(status, status)
    state, actionable = TRACKING.get(value, ("Status not recorded", None))
    if not linked:
        state = "Item Template not linked"
    elif not readable:
        state = "Item status unavailable"
    return {"item_status": status, "normalized_status": value if value in TRACKING else None,
            "tracking": state, "display_complete": state == "In display", "actionable": actionable}


def item_display_by_template(templates):
    names = sorted({name for name in templates if name})
    if not names or not frappe.has_permission("Item", "read"):
        return {}
    try:
        rows = frappe.get_list("Item", filters={"name": ("in", names)},
                               fields=["name", "status"], limit_page_length=len(names))
    except frappe.PermissionError:
        return {}
    return {row.name: project_item_display(row.get("status"), readable=True)
            for row in rows if "status" in row}


@frappe.whitelist(methods=["GET"])
def get_item_display_readiness(model_code):
    doc = frappe.get_doc("Product Lifecycle", model_code)
    doc.check_permission("read")
    template = doc.get("item_template")
    return item_display_by_template([template]).get(template) or project_item_display(
        None, linked=bool(template),
    )
