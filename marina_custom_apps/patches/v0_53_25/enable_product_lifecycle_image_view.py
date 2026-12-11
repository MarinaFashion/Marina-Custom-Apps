"""Initialize native image references and retire the superseded standard Gallery page."""

import frappe

from marina_custom_apps.marina_custom_apps.doctype.product_lifecycle.image import lifecycle_image


def execute():
    page = frappe.db.get_value(
        "Page", "product-lifecycle-gallery", ["module", "standard"], as_dict=True,
    )
    if page and page.module == "Marina Custom Apps" and page.standard == "Yes":
        frappe.delete_doc("Page", "product-lifecycle-gallery", ignore_permissions=True)

    after = ""
    while True:
        models = frappe.get_all(
            "Product Lifecycle", filters={"name": (">", after)},
            fields=["name", "item_template", "intake_picture", "classification_photo", "classification_image"],
            order_by="name asc", limit_page_length=100,
        )
        if not models:
            return
        item_names = sorted({model.item_template for model in models if model.item_template})
        photos = {}
        if item_names:
            photos = {
                row.name: row.image
                for row in frappe.get_all(
                    "Item", filters={"name": ("in", item_names)}, fields=["name", "image"],
                    limit_page_length=len(item_names),
                )
            }
        for model in models:
            image = (
                lifecycle_image(photos.get(model.item_template), getattr(model, "intake_picture", None))
                or lifecycle_image(None, model.classification_photo)
            )
            if image != (model.classification_image or ""):
                frappe.db.set_value(
                    "Product Lifecycle", model.name, "classification_image", image, update_modified=False,
                )
        after = models[-1].name
