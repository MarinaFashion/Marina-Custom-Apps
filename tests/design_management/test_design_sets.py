"""Regression tests for set reporting, link rules and the Item payload."""
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]


class Invalid(ValueError):
    pass


class Row(dict):
    __getattr__ = dict.__getitem__


def load(module_name, path):
    spec = importlib.util.spec_from_file_location(module_name, ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def piece(name, category="Uppers", **values):
    return Row({"name": name, "category": category, "mood_board": "M",
                "set_partner": None, "part_of_set": 0,
                "production_items": [], "production_size_breakdown": [],
                "production_currency": "SAR", "production_total_qty": 0,
                "production_total_cost": 0} | values)


class DesignSetsTest(unittest.TestCase):
    def setUp(self):
        self.frappe = ModuleType("frappe")
        self.frappe._ = lambda text: text
        self.frappe.throw = Mock(side_effect=Invalid)
        self.frappe.PermissionError = PermissionError
        self.frappe.whitelist = lambda *a, **kw: lambda f: f
        self.frappe.db = SimpleNamespace(exists=lambda *_: False, set_value=Mock())
        self.registry = {}
        self.frappe.get_doc = lambda _, name: self.registry[name]
        self.frappe.has_permission = lambda *_a, **_kw: True
        self.frappe.get_meta = lambda _: SimpleNamespace(has_field=lambda f: True)
        utils = ModuleType("frappe.utils")
        utils.cint = lambda v: int(v or 0)
        utils.flt = lambda v, prec=2: round(float(v or 0), prec)
        modules = {
            "frappe": self.frappe, "frappe.utils": utils,
            "marina_custom_apps.design_management.security.role_access": SimpleNamespace(require_action=lambda _: None),
            "marina_custom_apps.design_management.item_field_mapping": SimpleNamespace(SYSTEM_FIELDS=set(), validate_item_field_mappings=lambda _: None),
            "marina_custom_apps.design_management.setup.size_reference": SimpleNamespace(get_size_catalog=lambda: ({"M": "Medium", "L": "Large"}, {})),
        }
        context = patch.dict(sys.modules, modules)
        context.start()
        self.addCleanup(context.stop)
        self.sets = load("marina_sets_under_test", "marina_custom_apps/design_management/design_sets.py")
        sys.modules["marina_custom_apps.design_management.design_sets"] = self.sets
        pkg = ModuleType("marina_custom_apps.design_management")
        pkg.design_sets = self.sets
        sys.modules[pkg.__name__] = pkg
        self.sets._lock_existing = lambda names: dict(self.registry)

    def pair(self, **values):
        top = piece("T", set_partner="B", part_of_set=1, **values)
        skirt = piece("B", "Bottoms", set_partner="T", part_of_set=1)
        return top, skirt

    def test_counts_once_even_when_bottom_is_first(self):
        top, skirt = self.pair(production_total_qty=100, production_total_cost=8000)
        skirt.update(production_total_qty=100, production_total_cost=8000)
        standalone = piece("X", subcategory="Top", production_total_qty=10, production_total_cost=130)
        groups = list(self.sets.product_groups([skirt, top, standalone]))
        self.assertEqual([(kind, [r.name for r in rs]) for kind, rs in groups],
                         [("Set", ["T", "B"]), ("Single", ["X"])])
        summary, incomplete = self.sets.commercial_summary(groups)
        self.assertEqual(incomplete, 0)
        self.assertEqual(summary[0], {"category": "Dresses", "subcategory": "Set",
                                      "products": 1, "qty": 100, "costs": {"SAR": 8000.0}})
        self.assertEqual(summary[1]["products"], 1)

    def test_incomplete_or_partially_visible_does_not_count(self):
        top, _ = self.pair(production_total_qty=100)
        self.assertEqual(self.sets.commercial_summary(self.sets.product_groups([top])), ([], 1))

    def test_set_stays_together_when_row_is_full(self):
        top, skirt = self.pair()
        rows = [piece(str(i)) for i in range(23)] + [top, skirt]
        grid = self.sets.pack_grid(self.sets.product_groups(rows))
        self.assertEqual([sum(len(g["parts"]) for g in line) for line in grid[0]], [8, 8, 7])
        self.assertEqual([x.name for x in grid[1][0][0]["parts"]], ["T", "B"])

    def test_bottom_can_link_and_receives_same_canonical_owner(self):
        top = piece("T")
        old = piece("B", "Bottoms")
        self.registry.update(T=top, B=old)
        current = piece("B", "Bottoms", part_of_set=1, set_partner="T",
                        get_doc_before_save=lambda: old)
        self.assertEqual(self.sets.validate_pair(current, old).name, "T")
        self.sets.sync_pair(current)
        self.frappe.db.set_value.assert_called_once_with(
            "Design Code", "T", {"part_of_set": 1, "set_partner": "B"})

    def test_wrong_category_multiple_members_and_cross_board_rejected(self):
        top = piece("T", part_of_set=1, set_partner="B")
        invalid = [piece("B"), piece("B", "Bottoms", set_partner="OTHER"),
                   piece("B", "Bottoms", mood_board="SECOND")]
        for peer in invalid:
            self.registry["B"] = peer
            with self.assertRaises(Invalid):
                self.sets.validate_pair(top, None)

    def test_existing_bottom_plan_cannot_be_replaced(self):
        top = piece("T", part_of_set=1, set_partner="B")
        self.registry["B"] = piece("B", "Bottoms", production_items=[Row(item_code="OLD")])
        with self.assertRaises(Invalid):
            self.sets.validate_pair(top, None)

    def test_linked_item_blocks_unlink_and_permission_is_required_for_pairing(self):
        top, skirt = self.pair(production_items=[Row(item_code="SET-01", production_key="k")])
        self.registry.update(T=top, B=skirt)
        self.frappe.db.exists = lambda doctype, _: doctype == "Design Item Creation"
        with self.assertRaises(Invalid):
            self.sets.validate_pair(piece("B", "Bottoms"), skirt)
        self.frappe.has_permission = lambda _dt, access, **kwargs: access != "write"
        top.set_partner = None
        top.part_of_set = 0
        current = piece("B", "Bottoms", set_partner="T", part_of_set=1)
        with self.assertRaises(Invalid):
            self.sets.validate_pair(current, None)

    def test_restricted_shared_overview_does_not_return_partner_data(self):
        top, skirt = self.pair(production_total_qty=120)
        self.registry.update(T=top, B=skirt)
        self.frappe.has_permission = lambda _dt, _access, *, doc: doc.name == "B"
        self.assertEqual(self.sets.overview("B"), {"complete": False})

    def test_same_item_payload_has_classification_and_size_codes(self):
        top, skirt = self.pair(production_items=[Row(production_key="k", item_code="SET-01",
                                                     color_name="Blue", unit_cost=80)],
                                production_size_breakdown=[Row(production_key="k", size="M", qty=10),
                                                           Row(production_key="k", size="L", qty=5)])
        self.registry.update(T=top, B=skirt)
        creation = load("marina_item_creation_under_test", "marina_custom_apps/design_management/item_creation.py")
        creation._configuration = lambda: ("Regular", "Nos", [
            Row(source_doctype="Design Code", source_field="category", target_field="category_test",
                apply_to="Both", required_for_creation=1)])
        result = creation._payload(top, "k", check_collision=False)
        self.assertEqual(result["template_code"], "SET-01")
        self.assertEqual([r["item_code"] for r in result["sizes"]], ["SET-01-M", "SET-01-L"])
        for values in result["mapped"].values():
            self.assertEqual(values["category_test"], "Dresses")
            self.assertEqual(values["custom_item_main_group"], "Dresses")
            self.assertEqual(values["item_sub_group"], "Set")
        with self.assertRaises(Invalid):
            creation._payload(skirt, "k", check_collision=False)

    def test_report_markup_one_highlighted_pair_and_separate_cards(self):
        from jinja2 import Environment
        top, skirt = self.pair(production_total_qty=100, production_total_cost=8000)
        for row in (top, skirt):
            row.update(design_number=row.name, report_image="", milestone_caption="Milestone " + row.name)
        groups = list(self.sets.product_groups([top, skirt]))
        summary, incomplete = self.sets.commercial_summary(groups)
        template = (ROOT / "marina_custom_apps/templates/design_collection_report.html").read_text()
        board = dict(title="Board", cover_heading="Board", cover="", season="", year="2027", drop=1,
                     grid_pages=self.sets.pack_grid(groups), commercial_summary=summary, incomplete_sets=incomplete)
        html = Environment(autoescape=True).from_string(template).render(boards=[board], logo="")
        self.assertEqual(html.count('class="pair"'), 1)
        self.assertIn("Milestone T", html)
        self.assertIn("Milestone B", html)
        self.assertEqual(html.count("SAR 8,000.00"), 1)


if __name__ == "__main__":
    unittest.main()
