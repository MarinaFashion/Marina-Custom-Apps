"""Focused parser tests for Excel-paste receiving workflow."""
import unittest
from unittest.mock import patch, Mock
import sys
from types import SimpleNamespace, ModuleType

from marina_custom_apps.purchasing.bulk_shipment_receiving import _parse, _decisions, _evaluate, _lookup, _document_lines, build_draft


class TestBulkShipmentPaste(unittest.TestCase):
    def test_excel_tab_separated_with_header(self):
        rows, errors = _parse("Item Code\tQty\nSKU-A\t2\nSKU-B\t3.5")
        self.assertFalse(errors)
        self.assertEqual(float(rows["SKU-A"]), 2.0)
        self.assertEqual(float(rows["SKU-B"]), 3.5)

    def test_duplicate_codes_aggregate(self):
        rows, errors = _parse("SKU-A\t2\nSKU-A\t1")
        self.assertFalse(errors)
        self.assertEqual(float(rows["SKU-A"]), 3.0)

    def test_negative_and_bad_quantity_are_rejected(self):
        rows, errors = _parse("SKU-A\t-4\nSKU-B\twrong\nSKU-C\t2")
        self.assertEqual(len(errors), 2)
        self.assertEqual(list(rows.keys()), ["SKU-C"])

    def test_review_decisions(self):
        result = _decisions([
            {"item_code": "SKU-A", "decision": "Accept", "po_item": "po-item-1"},
            {"item_code": "SKU-B", "decision": "Reject"},
        ])
        self.assertEqual(result["SKU-A"]["po_item"], "po-item-1")
        self.assertEqual(result["SKU-B"]["decision"], "Reject")

    def test_duplicates_within_review_decisions_are_blocked(self):
        with self.assertRaises(Exception):
            _decisions([
                {"item_code": "SKU-A", "decision": "Accept"},
                {"item_code": "SKU-A", "decision": "Reject"},
            ])

    def test_receive_without_po_decision_is_explicit(self):
        row = _decisions([{
            "item_code": "SKU-A", "decision": "Receive Without PO",
            "rate": "12.50", "warehouse": "Stores - M"
        }])["SKU-A"]
        self.assertEqual(row["rate"], "12.50")
        self.assertEqual(row["decision"], "Receive Without PO")

    def test_invalid_review_action_rejected(self):
        with self.assertRaises(Exception):
            _decisions([{"item_code": "SKU-A", "decision": "Force PO Closed"}])

    def test_existing_variant_without_available_po_is_exception_not_invalid(self):
        with patch("marina_custom_apps.purchasing.bulk_shipment_receiving._lookup",
                   return_value=({}, {"SKU-A": "STYLE-A"}, {})):
            rows, errors = _evaluate("SKU-A\t6", "SUPPLIER", "COMPANY")
        self.assertFalse(errors)
        self.assertEqual(rows[0]["status"], "No Available PO")
        self.assertFalse(rows[0]["candidates"])

    def test_nonexistent_item_cannot_be_received_without_po(self):
        with patch("marina_custom_apps.purchasing.bulk_shipment_receiving._lookup",
                   return_value=({}, {}, {})):
            rows, errors = _evaluate("BAD-SKU\t6", "SUPPLIER", "COMPANY")
        self.assertFalse(errors)
        self.assertEqual(rows[0]["status"], "Invalid Item")
        self.assertNotIn("variance", rows[0])

    def test_without_po_creates_unlinked_unsaved_receipt_item(self):
        class UnsavedReceipt:
            def __init__(self):
                self.items = []
                self.conversion_rate = 1

            def append(self, fieldname, value):
                self.items.append(value)

            def as_dict(self):
                return {"items": self.items, "currency": self.currency}

        no_po = {"item_code": "SKU-A", "status": "No Available PO",
                 "receipt_qty": 6, "candidates": []}
        item = SimpleNamespace(name="SKU-A", item_name="Sample", description="Sample",
                               disabled=0, is_stock_item=1, stock_uom="Nos")
        with (
            patch("marina_custom_apps.purchasing.bulk_shipment_receiving._evaluate",
                  return_value=([no_po], [])),
            patch("marina_custom_apps.purchasing.bulk_shipment_receiving.frappe") as frappe_mock,
        ):
            frappe_mock.db.get_value.return_value = SimpleNamespace(company="COMPANY", is_group=0, disabled=0)
            frappe_mock.db.exists.return_value = True
            frappe_mock.get_cached_value.return_value = "SAR"
            frappe_mock.has_permission.return_value = True
            frappe_mock.get_doc.return_value = item
            frappe_mock.new_doc.return_value = UnsavedReceipt()
            result = build_draft(
                "SKU-A\t6", "SUPPLIER", "COMPANY",
                decisions=[{"item_code": "SKU-A", "decision": "Receive Without PO",
                            "rate": "12.50", "warehouse": "Stores - M"}],
                currency="SAR", conversion_rate=1, warehouse="Stores - M",
            )
        row = result["items"][0]
        self.assertIsNone(row["purchase_order"])
        self.assertIsNone(row["purchase_order_item"])
        self.assertEqual(row["qty"], 6)
        self.assertEqual(row["rate"], 12.5)
        self.assertEqual(row["amount"], 75)
        self.assertEqual(row["warehouse"], "Stores - M")

    def test_without_po_rejects_zero_rate_before_draft(self):
        no_po = {"item_code": "SKU-A", "status": "No Available PO",
                 "receipt_qty": 6, "candidates": []}
        with (
            patch("marina_custom_apps.purchasing.bulk_shipment_receiving._evaluate",
                  return_value=([no_po], [])),
            patch("marina_custom_apps.purchasing.bulk_shipment_receiving.frappe.db.get_value",
                  return_value=SimpleNamespace(company="COMPANY", is_group=0, disabled=0)),
            patch("marina_custom_apps.purchasing.bulk_shipment_receiving.frappe.has_permission",
                  return_value=True),
        ):
            with self.assertRaisesRegex(Exception, "must be greater than zero"):
                build_draft(
                    "SKU-A\t6", "SUPPLIER", "COMPANY",
                    decisions=[{"item_code": "SKU-A", "decision": "Receive Without PO",
                                "rate": "0", "warehouse": "Stores - M"}],
                    currency="SAR", conversion_rate=1, warehouse="Stores - M",
                )

    def test_history_aggregates_all_po_and_receipts_without_matching_closed_orders(self):
        def po(name, status, date, qty, received, rate, factor=1, title="STYLE-A"):
            return (
                SimpleNamespace(name=name, title=title, status=status, currency="CNY",
                                transaction_date=date, creation=date),
                SimpleNamespace(name=name + "-line", idx=1, item_code="SKU-A", qty=qty,
                                received_qty=received, conversion_factor=factor,
                                uom="Nos", stock_uom="Nos", rate=rate),
            )

        def pr(qty, is_return=False):
            return (SimpleNamespace(is_return=is_return),
                    SimpleNamespace(item_code="SKU-A", qty=qty, conversion_factor=1))

        orders = [
            po("PO-3", "Completed", "2026-09-01", 90, 90, 360, factor=2),
            po("PO-1", "Closed", "2026-08-01", 20, 15, 180, title="Older title"),
            po("PO-2", "To Receive", "2026-08-15", 10, 5, 180),
        ]
        receipts = [pr(190), pr(12), pr(-2, True), pr(1, True)]
        with (
            patch("marina_custom_apps.purchasing.bulk_shipment_receiving.frappe") as mock,
            patch("marina_custom_apps.purchasing.bulk_shipment_receiving._document_lines",
                  side_effect=[orders, receipts]),
        ):
            mock.has_permission.return_value = True
            mock.get_list.return_value = [SimpleNamespace(name="SKU-A", variant_of="STYLE-A")]
            matches, templates, history = _lookup("SUPPLIER", "COMPANY", ["SKU-A"])
        self.assertEqual(history["SKU-A"]["po_qty"], 210)
        self.assertEqual(history["SKU-A"]["previous_received"], 199)
        self.assertEqual(history["SKU-A"]["historical_po"]["po"], "PO-3")
        self.assertEqual(history["SKU-A"]["historical_po"]["rate"], 180)
        self.assertEqual(len(matches["SKU-A"]), 1)
        self.assertEqual(matches["SKU-A"][0]["po"], "PO-2")
        self.assertEqual(matches["SKU-A"][0]["outstanding_qty"], 5)
        with patch("marina_custom_apps.purchasing.bulk_shipment_receiving._lookup",
                   return_value=(matches, templates, history)):
            rows, _ = _evaluate("SKU-A\t6", "SUPPLIER", "COMPANY", "CNY")
        self.assertEqual(rows[0]["po_qty"], 210)
        self.assertEqual(rows[0]["previous_received"], 199)
        self.assertEqual(rows[0]["outstanding_qty"], 5)
        self.assertEqual(rows[0]["variance"], -5)

    def test_only_readable_submitted_supplier_company_parents_are_used(self):
        line = SimpleNamespace(parent="PO-allowed", item_code="SKU-A")
        other = SimpleNamespace(parent="PO-excluded", item_code="SKU-A")
        with patch("marina_custom_apps.purchasing.bulk_shipment_receiving.frappe") as mock:
            mock.get_all.return_value = [line, other]
            mock.get_list.return_value = [SimpleNamespace(name="PO-allowed")]
            result = list(_document_lines("Purchase Order", "S", "C", ["SKU-A"],
                                         ["name"], ["parent", "item_code"]))
        self.assertEqual([item for _, item in result], [line])
        self.assertEqual(mock.get_list.call_args.kwargs["filters"]["docstatus"], 1)
        self.assertEqual(mock.get_list.call_args.kwargs["filters"]["supplier"], "S")
        self.assertEqual(mock.get_list.call_args.kwargs["filters"]["company"], "C")

    def test_completed_po_preview_uses_history_and_needs_no_manual_rate(self):
        history = {"SKU-A": {"po_qty": 180, "previous_received": 185,
                             "historical_po": {"po": "PO-old", "po_title": "STYLE-A",
                                               "status": "Completed", "currency": "CNY", "rate": 180}}}
        with patch("marina_custom_apps.purchasing.bulk_shipment_receiving._lookup",
                   return_value=({}, {"SKU-A": "STYLE-A", "SKU-B": "STYLE-A"}, history)):
            rows, _ = _evaluate("SKU-A\t6\nSKU-B\t3", "S", "C", "CNY")
            mismatch, _ = _evaluate("SKU-A\t6", "S", "C", "SAR")
        self.assertEqual(rows[0]["status"], "No Available PO")
        self.assertFalse(rows[0]["requires_rate"])
        self.assertEqual(rows[0]["po_qty"], 180)
        self.assertEqual(rows[0]["previous_received"], 185)
        self.assertEqual(rows[0]["outstanding_qty"], 0)
        self.assertEqual(rows[0]["variance"], 11)
        self.assertTrue(rows[1]["requires_rate"])
        self.assertEqual(rows[1]["po_qty"], 0)
        self.assertEqual(rows[1]["variance"], 3)
        self.assertEqual(mismatch[0]["status"], "Currency Mismatch")

    def test_cumulative_variance_for_screenshot_variants(self):
        # Includes a fully received PO with prior unlinked excess.
        codes = ["XS", "S", "M", "L"]
        ordered = [140, 160, 140, 110]
        previous = [136, 137, 136, 136]
        outstanding = [4, 23, 4, 0]
        incoming = [18, 15, 5, 4]
        history = {}
        matches = {}
        for code, po_qty, received, open_qty in zip(codes, ordered, previous, outstanding):
            history[code] = {"po_qty": po_qty, "previous_received": received,
                             "historical_po": {"po_title": "STYLE", "currency": "CNY", "rate": 180}}
            if open_qty:
                matches[code] = [{"po_title": "STYLE", "currency": "CNY", "outstanding_qty": open_qty}]
        with patch("marina_custom_apps.purchasing.bulk_shipment_receiving._lookup",
                   return_value=(matches, dict.fromkeys(codes, "STYLE"), history)):
            rows, errors = _evaluate("\n".join(f"{code}\t{qty}" for code, qty in zip(codes, incoming)),
                                     "S", "C", "CNY")
        self.assertFalse(errors)
        self.assertEqual([row["variance"] for row in rows], [14, -8, 1, 30])
        self.assertEqual([row["outstanding_qty"] for row in rows], outstanding)
        self.assertEqual(rows[-1]["status"], "No Available PO")

    def test_cumulative_variance_and_open_balance_both_require_review(self):
        codes = ["A", "B", "C", "D"]
        history = {code: {"po_qty": 100, "previous_received": received}
                   for code, received in zip(codes, [90, 90, 90, 80])}
        matches = {code: [{"po_title": "STYLE", "currency": "CNY", "outstanding_qty": open_qty}]
                   for code, open_qty in zip(codes, [5, 10, 10, 10])}
        with patch("marina_custom_apps.purchasing.bulk_shipment_receiving._lookup",
                   return_value=(matches, dict.fromkeys(codes, "STYLE"), history)):
            rows, errors = _evaluate("A\t10\nB\t10\nC\t15\nD\t10", "S", "C", "CNY")
        self.assertFalse(errors)
        self.assertEqual([row["variance"] for row in rows], [0, 0, 5, -10])
        self.assertEqual([row["status"] for row in rows], ["Variance", "Matched", "Variance", "Variance"])

    def test_historical_receipt_rate_and_header_warehouse_are_authoritative(self):
        class UnsavedReceipt:
            def __init__(self):
                self.items = []

            def append(self, fieldname, value):
                self.items.append(value)

            def as_dict(self):
                return {"items": self.items, "set_warehouse": self.set_warehouse}

        row = {"item_code": "SKU-A", "status": "No Available PO", "receipt_qty": 6,
               "candidates": [], "historical_po": {"currency": "CNY", "rate": 180}}
        item = SimpleNamespace(name="SKU-A", item_name="Sample", description="Sample",
                               disabled=0, is_stock_item=1, stock_uom="Nos")
        with (
            patch("marina_custom_apps.purchasing.bulk_shipment_receiving._evaluate",
                  return_value=([row], [])),
            patch("marina_custom_apps.purchasing.bulk_shipment_receiving.frappe") as mock,
        ):
            mock.db.get_value.return_value = SimpleNamespace(company="COMPANY", is_group=0, disabled=0)
            mock.db.exists.return_value = True
            mock.get_cached_value.return_value = "SAR"
            mock.has_permission.return_value = True
            mock.get_doc.return_value = item
            mock.new_doc.return_value = UnsavedReceipt()
            result = build_draft("SKU-A\t6", "SUPPLIER", "COMPANY",
                decisions=[{"item_code": "SKU-A", "decision": "Receive Without PO",
                            "rate": "999", "warehouse": "Ignored"}],
                currency="CNY", conversion_rate=0.52, warehouse="Header Warehouse")
        saved = result["items"][0]
        self.assertEqual(saved["rate"], 180)
        self.assertEqual(saved["price_list_rate"], 180)
        self.assertEqual(saved["amount"], 1080)
        self.assertAlmostEqual(saved["base_amount"], 561.6)
        self.assertEqual(saved["warehouse"], "Header Warehouse")
        self.assertEqual(result["set_warehouse"], "Header Warehouse")
        self.assertIsNone(saved["purchase_order"])
        self.assertIsNone(saved["purchase_order_item"])

    def test_mixed_receipt_uses_header_warehouse_and_currency_conversion_for_all_rows(self):
        class Receipt:
            def __init__(self):
                self.conversion_rate = 0.5
                self.items = []

            def append(self, fieldname, value):
                self.items.append(value)

            def set(self, fieldname, value):
                setattr(self, fieldname, value)

            def as_dict(self):
                return {"items": [vars(row) if isinstance(row, SimpleNamespace) else row
                                  for row in self.items],
                        "conversion_rate": self.conversion_rate}

        class MappedItem(SimpleNamespace):
            def get(self, fieldname):
                return getattr(self, fieldname, None)

        candidate = {"po": "PO-open", "po_item": "PO-open-line"}
        linked = {"item_code": "SKU-A", "status": "Matched", "receipt_qty": 4,
                  "candidates": [candidate]}
        extra = {"item_code": "SKU-B", "status": "No Available PO", "receipt_qty": 2,
                 "candidates": [], "historical_po": {"currency": "CNY", "rate": 180}}
        item = SimpleNamespace(name="SKU-B", item_name="Sample", description="Sample",
                               disabled=0, is_stock_item=1, stock_uom="Nos")
        target = Receipt()
        target.items = [MappedItem(item_code="SKU-A", purchase_order="PO-open",
                                   purchase_order_item="PO-open-line", conversion_factor=2,
                                   rate=360, warehouse="Old Warehouse")]
        path = "erpnext.buying.doctype.purchase_order.purchase_order"
        mapper = ModuleType(path)
        mapper.make_purchase_receipt = Mock(return_value=target)
        with (
            patch.dict(sys.modules, {path: mapper}),
            patch("marina_custom_apps.purchasing.bulk_shipment_receiving._evaluate",
                  return_value=([linked, extra], [])),
            patch("marina_custom_apps.purchasing.bulk_shipment_receiving.frappe") as mock,
        ):
            mock.db.get_value.return_value = SimpleNamespace(company="COMPANY", is_group=0, disabled=0)
            mock.db.exists.return_value = True
            mock.get_cached_value.return_value = "SAR"
            mock.has_permission.return_value = True
            mock.get_doc.return_value = item
            mock.get_list.return_value = [SimpleNamespace(name="PO-open", currency="CNY")]
            result = build_draft("SKU-A\t4\nSKU-B\t2", "SUPPLIER", "COMPANY",
                decisions=[{"item_code": "SKU-A", "decision": "Accept", "po_item": "PO-open-line"},
                           {"item_code": "SKU-B", "decision": "Receive Without PO"}],
                currency="CNY", conversion_rate=0.52, warehouse="Header Warehouse")
        first, second = result["items"]
        self.assertEqual(first["purchase_order_item"], "PO-open-line")
        self.assertEqual(first["qty"], 2)
        self.assertEqual(first["rate"], 360)
        self.assertAlmostEqual(first["base_amount"], 374.4)
        self.assertIsNone(second["purchase_order_item"])
        self.assertEqual(second["rate"], 180)
        self.assertEqual(result["conversion_rate"], 0.52)
        self.assertTrue(all(row["warehouse"] == "Header Warehouse" for row in result["items"]))
        mapper.make_purchase_receipt.assert_called_once_with(
            "PO-open", target_doc=None, args={"filtered_children": ["PO-open-line"]})

    def test_zero_qty_is_excluded(self):
        rows, errors = _parse("SKU-A\t0\nSKU-B\t1")
        self.assertFalse(errors)
        self.assertEqual(list(rows), ["SKU-B"])


if __name__ == "__main__":
    unittest.main()


