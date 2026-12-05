"""Regression tests for optional DC Dispatch Mood Board target filter."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from marina_custom_apps.dc_dispatch.services import metadata, run_service


class TestMoodBoardFilter(unittest.TestCase):
    def setUp(self):
        self.settings = SimpleNamespace(
            item_main_group_field="custom_item_main_group",
            item_subgroup_field="item_sub_group",
        )
        self.meta = SimpleNamespace(
            get_field=lambda name: SimpleNamespace(fieldtype="Data")
        )

    def test_blank_filter_keeps_existing_target_scope(self):
        run = SimpleNamespace(item_year="2027", mood_board="")
        with patch.object(metadata.frappe, "get_meta", return_value=self.meta):
            self.assertEqual(
                metadata.standard_target_filters(run, self.settings),
                [("item_year", "2027")],
            )

    def test_selected_filter_maps_to_item_colour_theme(self):
        run = SimpleNamespace(item_year="2027", mood_board="Theme A")
        with patch.object(metadata.frappe, "get_meta", return_value=self.meta):
            self.assertEqual(
                metadata.standard_target_filters(run, self.settings),
                [("item_year", "2027"), ("colour_theme", "Theme A")],
            )

    def test_cascading_options_follow_year_and_theme(self):
        rows = [
            {"item_year": "2027", "colour_theme": "Theme A",
             "custom_item_main_group": "Dresses"},
            {"item_year": "2027", "colour_theme": "Theme B",
             "custom_item_main_group": "Uppers"},
            {"item_year": "2026", "colour_theme": "Theme C",
             "custom_item_main_group": "Bottoms"},
        ]
        with patch.object(metadata.frappe, "get_meta", return_value=self.meta), \
             patch.object(metadata.frappe, "get_single", return_value=self.settings), \
             patch.object(metadata.frappe, "get_all", return_value=rows):
            result = metadata.get_target_filter_options(
                item_year="2027", mood_board="Theme A"
            )
        self.assertEqual(result["options"]["mood_board"], ["Theme A", "Theme B"])
        self.assertEqual(result["options"]["main_group"], ["Dresses"])
        self.assertEqual(result["fieldnames"]["mood_board"], "colour_theme")

    def test_stale_loaded_templates_are_rejected(self):
        run = SimpleNamespace(mood_board="Theme A", items=[
            SimpleNamespace(item_template="ITEM-A"),
            SimpleNamespace(item_template="ITEM-B"),
        ])
        with patch.object(run_service, "validate_configured_field"), \
             patch.object(run_service.frappe, "get_all", return_value=["ITEM-A"]), \
             patch.object(run_service, "_", side_effect=lambda text: text), \
             patch.object(run_service.frappe, "throw", side_effect=lambda message: (_ for _ in ()).throw(ValueError(message))):
            with self.assertRaisesRegex(ValueError, "ITEM-B"):
                run_service._validate_target_mood_board(run)

    def test_all_matching_templates_are_accepted(self):
        run = SimpleNamespace(mood_board="Theme A", items=[
            SimpleNamespace(item_template="ITEM-A")
        ])
        with patch.object(run_service, "validate_configured_field"), \
             patch.object(run_service.frappe, "get_all", return_value=["ITEM-A"]):
            run_service._validate_target_mood_board(run)

    def test_blank_filter_does_not_query_item_master(self):
        run = SimpleNamespace(mood_board="", items=[
            SimpleNamespace(item_template="ITEM-A")
        ])
        with patch.object(run_service.frappe, "get_all") as get_all:
            run_service._validate_target_mood_board(run)
        get_all.assert_not_called()

    def test_hash_changes_only_for_nonblank_mood_board(self):
        run = SimpleNamespace(
            company="Example", sales_from_date=None, sales_to_date=None,
            minimum_match_percent=100, source_warehouse="DC",
            item_year="2027", season="Ramadan", collection="Ramadan",
            drop="Drop 01", main_group=None, subgroup=None,
            reference_fields=[], item_filters=[], items=[], store_rules=[],
        )
        legacy = run_service._calculation_input_hash(run)
        run.mood_board = ""
        self.assertEqual(run_service._calculation_input_hash(run), legacy)
        run.mood_board = "Theme A"
        theme_a = run_service._calculation_input_hash(run)
        self.assertNotEqual(theme_a, legacy)
        run.mood_board = "Theme B"
        self.assertNotEqual(run_service._calculation_input_hash(run), theme_a)
