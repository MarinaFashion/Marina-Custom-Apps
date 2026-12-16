"""Contract tests for safe reassignment; real-role Demo checks are separate."""
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

MODULE = (Path(__file__).resolve().parents[1] / "marina_custom_apps"
          / "design_management" / "mood_board_move.py")
ACTION_MODULE = "marina_custom_apps.design_management.security.role_access"
TECH_MODULE = "marina_custom_apps.design_management.clean_milestones.tech_pack_matching"
BASE = dict(year=2027, season="Summer", collection="Hajj",
            drop="Drop- 01", display_date="2027-05-01")
REV = "2026-12-16 10:00:00"


class Denied(Exception):
    pass


class Record(SimpleNamespace):
    def get(self, key):
        return getattr(self, key, None)

    def has_permission(self, permission):
        return permission not in getattr(self, "denied", ())

    def check_permission(self, permission):
        if not self.has_permission(permission):
            raise Denied(permission)


def design(name, kind="Dresses", partner=None):
    return Record(name=name, category=kind, set_partner=partner,
                  part_of_set=bool(partner), mood_board="A", docstatus=0,
                  modified=REV, tech_pack_not_required=1, designer="designer",
                  add_comment=Mock(), **BASE)


class MoveTests(unittest.TestCase):
    def setUp(self):
        self.frappe = ModuleType("frappe")
        self.frappe.db = Mock()
        self.frappe.db.exists.return_value = False
        self.frappe.db.sql.return_value = []
        self.frappe.PermissionError = Denied

        def fail(message, kind=ValueError):
            raise kind(message)

        self.frappe.throw = fail
        self.frappe.whitelist = lambda **kw: lambda fn: fn
        utils = ModuleType("frappe.utils")
        utils.cint = lambda v: int(v or 0)
        utils.get_datetime = lambda v: v
        self.role = ModuleType(ACTION_MODULE)
        self.role.can_action = Mock(return_value=True)
        self.tech = ModuleType(TECH_MODULE)
        self.tech.tech_pack_board_for = lambda d: d.get("tech_pack_source_board") or d.get("mood_board")
        with patch.dict(sys.modules, {"frappe": self.frappe,
                                     "frappe.utils": utils, ACTION_MODULE: self.role}):
            spec = importlib.util.spec_from_file_location("move_under_test", MODULE)
            self.move = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.move)
        self.records = {
            ("Mood Board", "A"): Record(name="A",docstatus=0,**BASE),
            ("Mood Board", "B"): Record(name="B",docstatus=0,**BASE),
            ("Design Code", "D1"): design("D1"),
        }
        self.frappe.get_doc = Mock(side_effect=lambda dt, name, **kw: self.records[dt, name])

    def run_move(self, modified=REV, reason="Rebalance display"):
        with patch.dict(sys.modules, {TECH_MODULE: self.tech}):
            return self.move.move("D1", "B", "A", modified, reason)

    def test_single_changes_only_board_and_protects_planning(self):
        self.assertEqual(self.run_move()["moved"], ["D1"])
        self.frappe.db.set_value.assert_called_once_with(
            "Design Code", "D1", {"mood_board":"B", "collection":"Hajj",
                                  "planning_pinned_after_board_move":1,
                                  "tech_pack_source_board":"A"})
        self.records["Design Code","D1"].add_comment.assert_called_once()

    def test_linked_pair_moves_together(self):
        self.records["Design Code","D1"] = design("D1","Uppers","D2")
        self.records["Design Code","D2"] = design("D2","Bottoms","D1")
        self.assertEqual(self.run_move()["moved"], ["D1","D2"])
        self.assertEqual(self.frappe.db.set_value.call_count, 2)

    def test_one_denied_pair_member_prevents_all_writes(self):
        self.records["Design Code","D1"] = design("D1","Uppers","D2")
        self.records["Design Code","D2"] = design("D2","Bottoms","D1")
        self.records["Design Code","D2"].denied = ("write",)
        with self.assertRaises(Denied): self.run_move()
        self.frappe.db.set_value.assert_not_called()

    def test_missing_action_denied_before_loading_documents(self):
        self.role.can_action.return_value = False
        with self.assertRaises(Denied): self.run_move()
        self.frappe.get_doc.assert_not_called()

    def test_stale_conflict_does_not_write(self):
        with self.assertRaisesRegex(ValueError,"Reload"):
            self.run_move(modified="2026-12-16 09:00:00")
        self.frappe.db.set_value.assert_not_called()

    def test_wrong_season_rejected(self):
        self.records["Mood Board","B"].season = "Winter"
        with self.assertRaisesRegex(ValueError,"destination must match"): self.run_move()
        self.frappe.db.set_value.assert_not_called()

    def test_cross_collection_retains_planning_and_tech_pack(self):
        board = self.records["Mood Board","B"]
        board.collection, board.display_date, board.drop = "Summer", "2027-06-01", "Drop- 02"
        self.records["Design Code","D1"].tech_pack_not_required = 0
        self.assertEqual(self.run_move()["moved"], ["D1"])
        self.frappe.db.set_value.assert_called_once_with(
            "Design Code", "D1", {"mood_board":"B", "collection":"Summer",
                                  "planning_pinned_after_board_move":1,
                                  "tech_pack_source_board":"A"})

    def test_second_move_does_not_reset_tech_pack_scope(self):
        self.records["Design Code","D1"].tech_pack_source_board = "ORIGINAL"
        self.run_move()
        self.assertEqual(self.frappe.db.set_value.call_args.args[2]["tech_pack_source_board"],"ORIGINAL")

    def test_existing_costing_rejected(self):
        self.frappe.db.exists.side_effect = lambda dt, _: dt == "Design Cost Breakdown"
        with self.assertRaisesRegex(ValueError,"Cost Breakdown"): self.run_move()
        self.frappe.db.set_value.assert_not_called()

    def test_dangling_pair_rejected(self):
        self.records["Design Code","D1"].part_of_set=1
        with self.assertRaisesRegex(ValueError,"Complete the linked set"): self.run_move()
        self.frappe.db.set_value.assert_not_called()

    def test_history_comment_is_escaped(self):
        self.run_move(reason="<move>")
        comment = self.records["Design Code","D1"].add_comment.call_args.args[1]
        self.assertIn("&lt;move&gt;", comment)
