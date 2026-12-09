"""Contract tests for the gallery's batched, read-only Desk endpoint."""

import importlib
import sys
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch


class ProductLifecycleGalleryTests(unittest.TestCase):
    def setUp(self):
        frappe = ModuleType("frappe")
        frappe._ = lambda value: value
        frappe.PermissionError = PermissionError
        frappe.whitelist = lambda **kwargs: lambda fn: fn
        frappe.has_permission = Mock(return_value=True)
        frappe.get_list = Mock(return_value=[])
        frappe.get_all = Mock(return_value=[])
        frappe.get_meta = Mock(return_value=SimpleNamespace(
            get_field=lambda name: SimpleNamespace(permlevel=0),
            get_permlevel_access=lambda **kwargs: [0],
        ))

        def throw(message, exception=ValueError):
            raise exception(message)

        frappe.throw = throw
        model = ModuleType("frappe.model")
        self.permitted = {
            "Product Lifecycle": ["name", "collection", "drop", "item_template", "classification_photo"],
            "Product Lifecycle Stage": ["stage", "status"],
            "Item": ["name", "image"],
        }
        model.get_permitted_fields = lambda doctype, **kwargs: self.permitted[doctype]
        module_name = (
            "marina_custom_apps.marina_custom_apps.page."
            "product_lifecycle_gallery.product_lifecycle_gallery"
        )
        with patch.dict(sys.modules, {"frappe": frappe, "frappe.model": model}):
            self.gallery = importlib.import_module(module_name)
        self.addCleanup(sys.modules.pop, module_name, None)
        self.frappe = frappe

    def test_page_uses_only_readable_parents_and_batches_card_details(self):
        limit = self.gallery.PAGE_SIZE
        rows = [
            {"name": f"R27-{index:03d}", "item_template": "ITEM" if index == 0 else None,
             "classification_photo": "/private/files/pilot.jpg" if index == 0 else None,
             "collection": "Ramadan", "drop": "Drop- 01"}
            for index in range(limit + 1)
        ]
        self.frappe.get_list.side_effect = [rows, [{"name": "ITEM", "image": "/files/item.jpg"}]]
        self.frappe.get_all.return_value = [
            {"parent": rows[0]["name"], "stage": "Classification", "status": "Verified"},
            {"parent": rows[0]["name"], "stage": "ERP PO", "status": "Blocked"},
            {"parent": rows[1]["name"], "stage": "Distribution", "status": "Verified"},
            {"parent": rows[2]["name"], "stage": "Display", "status": "Recorded"},
        ]
        page = self.gallery.get_cards(code="r27-", collection="Ramadan", drop="Drop- 01", after="R26-999")
        self.assertEqual(len(page["cards"]), limit)
        self.assertEqual(page["next_after"], rows[limit - 1]["name"])
        self.assertEqual(self.frappe.get_list.call_count, 2)
        self.frappe.get_all.assert_called_once()
        args = self.frappe.get_list.call_args_list[0].kwargs
        self.assertEqual(args["limit_page_length"], limit + 1)
        self.assertIn(["name", "like", "R27-%"], args["filters"])
        self.assertIn(["name", ">", "R26-999"], args["filters"])
        self.assertIn(["collection", "=", "Ramadan"], args["filters"])
        self.assertIn(["drop", "=", "Drop- 01"], args["filters"])
        stage_filters = self.frappe.get_all.call_args.kwargs["filters"]
        self.assertEqual(stage_filters["parent"], ("in", [row["name"] for row in rows[:limit]]))
        self.assertEqual(stage_filters["parenttype"], "Product Lifecycle")
        self.assertEqual(stage_filters["parentfield"], "stages")
        self.assertEqual(page["cards"][0]["item_photo"], "/files/item.jpg")
        self.assertEqual(page["cards"][0]["fallback_photo"], "/private/files/pilot.jpg")
        self.assertEqual([card["readiness"] for card in page["cards"][:4]],
                         ["Blocked", "Distribution verified", "In progress", "No recorded progress"])

    def test_unreadable_parent_permission_stops_before_queries(self):
        self.frappe.has_permission.return_value = False
        with self.assertRaises(PermissionError):
            self.gallery.get_cards()
        self.frappe.get_list.assert_not_called()
        self.frappe.get_all.assert_not_called()

    def test_unreadable_stage_and_item_fields_are_omitted(self):
        self.permitted["Product Lifecycle Stage"] = ["stage"]
        self.permitted["Item"] = ["name"]
        self.frappe.get_list.return_value = [{"name": "R27-1", "item_template": "ITEM"}]
        page = self.gallery.get_cards()
        self.assertIsNone(page["cards"][0]["readiness"])
        self.assertIsNone(page["cards"][0]["item_photo"])
        self.assertIsNone(page["next_after"])
        self.frappe.get_list.assert_called_once()
        self.frappe.get_all.assert_not_called()

    def test_unreadable_stage_table_is_omitted(self):
        self.frappe.get_meta.return_value.get_field = lambda name: SimpleNamespace(permlevel=1)
        self.frappe.get_list.return_value = [{"name": "R27-1"}]
        self.assertIsNone(self.gallery.get_cards()["cards"][0]["readiness"])
        self.frappe.get_all.assert_not_called()

    def test_empty_and_invalid_searches_do_not_fetch_stage_or_item_rows(self):
        with self.assertRaisesRegex(ValueError, "model code"):
            self.gallery.get_cards(code="%")
        self.frappe.get_list.assert_not_called()
        self.assertEqual(self.gallery.get_cards(), {"cards": [], "next_after": None})
        self.frappe.get_list.assert_called_once()
        self.frappe.get_all.assert_not_called()

    def test_readiness_only_uses_saved_stage_statuses(self):
        cases = (
            ({"Display": "Verified"}, "Display verified"),
            ({"Classification": "Verified", "Distribution": "Recorded"}, "Classification verified"),
            ({"Landed Cost": "Not applicable"}, "No recorded progress"),
            ({"Magento Catalog": "Recorded"}, "In progress"),
        )
        for stages, expected in cases:
            with self.subTest(stages=stages):
                self.assertEqual(self.gallery._readiness(stages), expected)
