"""Standalone regression tests for GL eligibility on old and new ERPNext."""
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch


class Row(dict):
    __getattr__ = dict.__getitem__


class GLNamingCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.frappe = ModuleType("frappe")
        self.frappe._ = lambda text: text
        self.frappe._dict = Row
        self.frappe.throw = lambda msg: self.fail_validation(msg)
        self.frappe.get_meta = lambda doctype: SimpleNamespace(has_field=lambda field: self.legacy_field)
        self.frappe.get_all = self.get_all
        self.legacy_field = False
        utils = ModuleType("frappe.utils")
        utils.cstr = lambda value: str(value or "")
        utils.flt = lambda value, precision: round(float(value), precision)
        utils.getdate = utils.now_datetime = lambda *args: None
        excluded = ModuleType("marina_custom_apps.pos_reconciliation.bank_reconciliation_exclusion_service")
        excluded.active_excluded_names = lambda *_: self.excluded
        excluded._source_key = lambda *_: None
        core = ModuleType("erpnext.accounts.doctype.gl_entry")
        core.gl_entry = ModuleType("gl_entry")
        self.core = core.gl_entry
        patches = patch.dict(sys.modules, {
            "frappe": self.frappe,
            "frappe.utils": utils,
            excluded.__name__: excluded,
            core.__name__: core,
        })
        patches.start()
        self.addCleanup(patches.stop)
        path = Path(__file__).with_name("bank_statement_gl_reconciliation_service.py")
        spec = importlib.util.spec_from_file_location("bank_gl_service_under_test", path)
        self.service = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.service)
        self.service._bank_gl_account = lambda _: "Bank GL"
        self.service._already_reconciled_gl_entries = lambda: self.reconciled
        self.service._pos_generated_journal_entries = lambda: {"POS-JE"}
        self.service._voucher_reference_map = lambda _: {}
        self.service._gl_reference = lambda *_: "REF"
        self.excluded = {"excluded01"}
        self.reconciled = {"matched001"}
        self.hash_id = "a123bc456d"
        self.old_id = "ACC-GLE-0001"
        self.rows = [
            self.row(self.old_id), self.row(self.hash_id, kind="Payment Entry"),
            self.row("cancelled1", cancelled=1), self.row("wrongbank1", account="Other"),
            self.row("posjournal", voucher="POS-JE"), self.row("excluded01"),
            self.row("matched001"), self.row("otherdoc01", kind="Sales Invoice"),
        ]

    @staticmethod
    def fail_validation(message):
        raise ValueError(message)

    @staticmethod
    def row(name, kind="Journal Entry", account="Bank GL", cancelled=0, voucher="OTHER"):
        return Row(name=name, account=account, is_cancelled=cancelled,
                   voucher_type=kind, voucher_no=voucher, posting_date="2026-12-15",
                   debit=10, credit=0, remarks="")

    def get_all(self, doctype, *, filters, **kwargs):
        self.assertEqual(doctype, "GL Entry")
        self.last_filters = filters
        def matches(value, want):
            if not isinstance(want, list):
                return value == want
            op, arg = want
            if op == "in":
                return value in arg
            self.assertEqual(op, "like")
            return value.startswith(arg.removesuffix("%"))
        return [row for row in self.rows
                if all(matches(row[field], want) for field, want in filters.items())]

    def test_stable_build_lists_both_formats_without_excluded_rows(self):
        rows = self.service._load_gl_rows("Bank")
        self.assertEqual([row.transaction_id for row in rows], [self.old_id, self.hash_id])
        self.assertNotIn("name", self.last_filters)

    def test_stable_build_revalidates_both_formats_by_exact_name(self):
        rows = self.service._current_gl_rows([self.old_id, self.hash_id], "Bank")
        self.assertEqual([row.name for row in rows], [self.old_id, self.hash_id])
        self.assertEqual(self.last_filters["name"], ["in", [self.old_id, self.hash_id]])

    def test_stable_build_keeps_save_eligibility_and_duplicate_checks(self):
        cases = {
            "matched001": "already reconciled",
            "excluded01": "have been excluded",
            "posjournal": "generated Journal Entries",
            "cancelled1": "no longer available",
            "wrongbank1": "no longer available",
            "otherdoc01": "no longer available",
            "missing001": "no longer available",
        }
        for name, error in cases.items():
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, error):
                self.service._current_gl_rows([name], "Bank")

    def test_legacy_job_keeps_prefix_guard_for_list_and_save(self):
        self.core.rename_gle_sle_docs = lambda: None
        self.assertEqual([x.name for x in self.service._load_gl_rows("Bank")], [self.old_id])
        self.assertEqual(self.last_filters["name"], ["like", "ACC-GLE-%"])
        self.assertEqual(self.service._current_gl_rows([self.old_id], "Bank")[0].name, self.old_id)
        with self.assertRaisesRegex(ValueError, "Only finalized"):
            self.service._current_gl_rows([self.hash_id], "Bank")

    def test_legacy_metadata_alone_fails_closed(self):
        self.legacy_field = True
        self.assertTrue(self.service._requires_legacy_gl_prefix())
        self.assertEqual([x.name for x in self.service._load_gl_rows("Bank")], [self.old_id])
        with self.assertRaisesRegex(ValueError, "Only finalized"):
            self.service._current_gl_rows([self.hash_id], "Bank")


if __name__ == "__main__":
    unittest.main()
