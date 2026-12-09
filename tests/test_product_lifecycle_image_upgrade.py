"""Check that the image-view patch changes only derived references and its retired page."""

import importlib
import sys
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, call, patch


class ProductLifecycleImageUpgradeTests(unittest.TestCase):
    def test_backfill_is_batched_and_preserves_original_photo(self):
        frappe = ModuleType("frappe")
        frappe.db = SimpleNamespace(
            get_value=Mock(return_value=SimpleNamespace(module="Marina Custom Apps", standard="Yes")),
            set_value=Mock(),
        )
        frappe.delete_doc = Mock()
        models = [
            SimpleNamespace(name="R27-C033-1A", item_template="R27-C033-1A",
                            classification_photo="/private/files/fallback.svg", classification_image=None),
            SimpleNamespace(name="R27-C042-1A", item_template=None,
                            classification_photo="/private/files/second.svg", classification_image=""),
            SimpleNamespace(name="R27-C043-1A", item_template=None,
                            classification_photo="/files/current.svg", classification_image="/files/current.svg"),
        ]
        frappe.get_all = Mock(side_effect=[models, [
            SimpleNamespace(name="R27-C033-1A", image="/files/item.svg"),
        ], []])
        path = "marina_custom_apps.patches.v0_53_25.enable_product_lifecycle_image_view"
        with patch.dict(sys.modules, {"frappe": frappe}):
            upgrade = importlib.import_module(path)
        self.addCleanup(sys.modules.pop, path, None)
        upgrade.execute()
        frappe.delete_doc.assert_called_once_with("Page", "product-lifecycle-gallery", ignore_permissions=True)
        self.assertEqual(frappe.db.set_value.call_args_list, [
            call("Product Lifecycle", "R27-C033-1A", "classification_image", "/files/item.svg",
                 update_modified=False),
            call("Product Lifecycle", "R27-C042-1A", "classification_image", "/private/files/second.svg",
                 update_modified=False),
        ])
        self.assertEqual(frappe.get_all.call_args_list[1].kwargs["filters"],
                         {"name": ("in", ["R27-C033-1A"])})
        self.assertEqual(frappe.get_all.call_args_list[-1].kwargs["filters"],
                         {"name": (">", "R27-C043-1A")})
        self.assertEqual(models[0].classification_photo, "/private/files/fallback.svg")

        frappe.db.get_value.return_value = SimpleNamespace(module="Local Customizations", standard="No")
        frappe.delete_doc.reset_mock()
        frappe.db.set_value.reset_mock()
        frappe.get_all.side_effect = [[]]
        upgrade.execute()
        frappe.delete_doc.assert_not_called()
        frappe.db.set_value.assert_not_called()
