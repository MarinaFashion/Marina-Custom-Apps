import hashlib
import importlib
import json
import sys
import unittest
from collections import Counter
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
from unittest.mock import patch


class Row(dict):
    __getattr__ = dict.get
    __setattr__ = dict.__setitem__


class HistoricalDispositionTests(unittest.TestCase):
    def setUp(self):
        name = "marina_custom_apps.marina_custom_apps.doctype.product_lifecycle.history"
        self.frappe = ModuleType("frappe")
        self.frappe.whitelist = lambda **kw: lambda method: method
        self.frappe.session = Row(user="scope-reviewer")
        self.frappe.parse_json = json.loads
        self.frappe.get_doc = lambda dt, code, **kw: self.models[code]
        self.frappe.only_for = lambda role: self.check_permission(role)
        self.frappe.throw = self.throw
        self.frappe.clear_document_cache = lambda *args: None
        self.allowed = True
        self.frappe.db = SimpleNamespace(set_value=self.set_value)
        utils = ModuleType("frappe.utils")
        utils.now_datetime = lambda: datetime(2026, 12, 11, 12)
        self.models, self.rows, self.writes = {}, {}, []
        with patch.dict(sys.modules, {"frappe": self.frappe, "frappe.utils": utils}):
            self.service = importlib.import_module(name)
        self.addCleanup(sys.modules.pop, name, None)
        self.original_baseline = self.service.baseline
        self.roster = {
            "LEGACY-01": ["2025", "Ramadan", "Drop- 02"],
            "LEGACY-HOLD": ["2026", "Summer", "Drop- 02"],
            "CURRENT-01": ["2027", "Ramadan", "Drop- 01"],
            "CURRENT-02": ["2027", "Ramadan", "Drop- 02"],
        }
        self.service.baseline = lambda required=False: {
            "models": self.roster, "known_holds": {"LEGACY-HOLD": ["Distribution", "ERP Price Upload"]},
            "approved_on": "2026-12-11",
        }

    @staticmethod
    def throw(message):
        raise ValueError(message)

    def check_permission(self, action):
        if not self.allowed:
            raise PermissionError(action)

    def set_value(self, doctype, name, values, *args):
        self.writes.append((doctype, name, values))
        if doctype == self.service.STAGE:
            self.rows[name].update(values)

    def document(self, code, year=None, season=None, drop=None):
        default = self.service.baseline()["models"].get(code) or ("2026", "Summer", "Drop- 02")
        doc = Row(name=code, item_year=year or default[0], season=season or default[1], drop=drop or default[2],
                  check_permission=self.check_permission, evidence=[], stages=[])
        for stage in (*self.service.DEPENDENCIES, *self.service.RETIRED_STAGES):
            row = Row(stage=stage, status="Unknown", name=f"{code}|{stage}", parent=code)
            self.rows[row.name] = row
            doc.stages.append(row)
        self.models[code] = doc
        return doc

    def entry(self, doc, stage, action="close"):
        return {"model_code": doc.name, "stage": stage, "year": doc.item_year, "season": doc.season,
                "expected_status": "Unknown", "action": action, "reason": "Management baseline review"}

    def test_exact_cohorts_and_disposition_counts(self):
        service = self.service
        model_data = service.baseline()["models"]
        counts = Counter()
        for code in model_data:
            doc = self.document(code)
            for row in doc.stages:
                if not service.baseline_disposition(doc, row.stage):
                    continue
                result, _ = service.decide(doc, row, self.entry(doc, row.stage), set())
                counts[result, service.baseline_disposition(doc, row.stage)] += 1
        self.assertEqual(counts, {
            ("Close", service.CLOSED): 7, ("Close", service.CONFIRMED): 23,
            ("Close", service.PLAN_READY): 1, ("Hold", service.CONFIRMED): 1,
            ("Hold", service.CLOSED): 1,
        })

    def test_preview_apply_retry_and_reopen_leave_workflow_and_evidence_untouched(self):
        service = self.service
        doc = self.document("LEGACY-01")
        row = self.rows[f"{doc.name}|PO Intake"]
        doc.evidence.append(Row(stage="Classification", reference_name="original"))
        payload = json.dumps([self.entry(doc, row.stage)])
        self.assertEqual(service.preview_historical_disposition(payload)["counts"], {"Close": 1})
        self.assertFalse(self.writes)
        self.assertEqual(service.reconcile_historical_disposition(payload)["counts"], {"Close": 1})
        self.assertEqual(row.status, "Unknown")
        self.assertEqual(doc.evidence[0].reference_name, "original")
        self.assertEqual(row.historical_disposition, service.CONFIRMED)
        self.assertEqual(row.historical_closed_by, "scope-reviewer")
        self.assertEqual(service.reconcile_historical_disposition(payload)["counts"], {"Unchanged": 1})
        self.assertEqual(len(self.writes), 2)
        service.reconcile_historical_disposition(json.dumps([self.entry(doc, row.stage, "reopen")]))
        self.assertEqual(row.historical_disposition, service.REOPENED)
        self.assertEqual(row.historical_closed_by, "scope-reviewer")
        self.assertEqual(service.preview_historical_disposition(payload)["counts"], {"Hold": 1})

    def test_future_models_holds_scope_drift_and_permissions(self):
        service = self.service
        unknown = self.document("NEW-REPEAT", "2027", "Ramadan", "Drop- 01")
        damaged = self.document("LEGACY-HOLD")
        payload = json.dumps([self.entry(unknown, "Distribution"), self.entry(damaged, "ERP Price Upload")])
        self.assertEqual(service.preview_historical_disposition(payload)["counts"], {"Hold": 1, "Ineligible": 1})
        doc = self.document("LEGACY-01")
        entry = self.entry(doc, "PO Intake")
        entry["year"] = "2026"
        self.assertEqual(service.preview_historical_disposition(json.dumps([entry]))["counts"], {"Stale": 1})
        self.allowed = False
        with self.assertRaises(PermissionError):
            service.reconcile_historical_disposition(payload)
        self.assertFalse(self.writes)

    def test_actual_change_reopens_and_readiness_omits_retired_price_stage(self):
        service = self.service
        doc = self.document("LEGACY-01")
        row = self.rows[f"{doc.name}|PO Intake"]
        row.historical_disposition = service.CONFIRMED
        previous = Row(stages=[Row(r) for r in doc.stages])
        row.exception_reason = "Current stock issue"
        service.protect_disposition(doc, previous)
        self.assertEqual(row.historical_disposition, service.REOPENED)
        with self.assertRaisesRegex(ValueError, "historical disposition service"):
            service.protect_disposition(doc, previous)
        doc.item_template = doc.name
        self.service.item_display_by_template = lambda templates: {
            doc.name: self.service.project_item_display("4- In Display", readable=True),
        }
        self.frappe.get_list = lambda *a, **kw: [doc]
        self.frappe.get_all = lambda *a, **kw: doc.stages
        result = service.get_stage_dispositions(json.dumps([doc.name]))
        self.assertFalse(service.RETIRED_STAGES.intersection(r["stage"] for r in result["models"][0]["stages"]))
        self.assertEqual(result["counts"]["Action required"], 1)
        self.assertTrue(result["models"][0]["item_display"]["display_complete"])


    def test_private_baseline_rejects_missing_or_changed_roster(self):
        service = self.service
        service.baseline = self.original_baseline
        data = json.dumps({"models": self.roster, "known_holds": {}}).encode()
        with TemporaryDirectory() as temp:
            filename = Path(temp) / "roster.json"
            self.frappe.get_site_path = lambda *args: str(filename)
            with self.assertRaisesRegex(ValueError, "checksum-verified"):
                service.baseline(required=True)
            filename.write_bytes(data + b" ")
            with patch.object(service, "BASELINE_SHA256", hashlib.sha256(data).hexdigest()):
                with self.assertRaisesRegex(ValueError, "checksum-verified"):
                    service.baseline(required=True)
                filename.write_bytes(data)
                self.assertEqual(service.baseline(required=True)["models"], self.roster)
