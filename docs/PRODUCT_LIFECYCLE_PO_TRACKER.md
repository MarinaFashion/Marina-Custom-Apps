# Product Lifecycle PO Tracker mapping

The 52 source columns produce 28 retained mappings and 24 retirements. Year and Season are separate authoritative fields. New intake requires Item Code and Image. Existing records may remain without an intake picture.

| Column | Source header | Lifecycle field | Handling |
| --- | --- | --- | --- |
| 1 | 0 | Retired | Tracker index. |
| 2 | Item Code | `model_code` |  |
| 3 | Design Code | `design_code` |  |
| 4 | Designer | `designer` |  |
| 5 | PO Created | `po_created` | Saved indicator from matching submitted PO. |
| 6 | Receiving | `receiving` | Saved indicator from linked submitted receipt or positive PO received quantity. |
| 7 | Collection | `collection` |  |
| 8 | Drop | `drop` |  |
| 9 | Mood Board | `mood_board` |  |
| 10 | Mood Board Seq | Retired | Legacy field hidden. |
| 11 | Display date | `planned_display_date` | Per-model display schedule. Item List updates are a separate operation. |
| 12 | Sequance | `order_sequence` |  |
| 13 | Notes | Retired |  |
| 14 | Related Set | `set_identifier` | Preserve exact Related Set for future Item handoff. |
| 15 | Item Main Group | `operational_main_group` |  |
| 16 | Family Rank | Retired |  |
| 17 | Item Sub Group | `operational_subgroup` |  |
| 18 | Color | `operational_color` |  |
| 19 | Eng Description | `description_en` |  |
| 20 | Description | `description_ar` |  |
| 21 | Image | `intake_picture` | One active photograph. Replace when the shoot image is available. |
| 22 | Shooting Image | Retired | Use the active Image field. |
| 23 | Campaign Selection | Retired | Legacy field hidden. |
| 24 | Check | Retired | Tracker helper. |
| 25 | XS | Retired | Size lines belong to PO. |
| 26 | S | Retired | Size lines belong to PO. |
| 27 | M | Retired | Size lines belong to PO. |
| 28 | L | Retired | Size lines belong to PO. |
| 29 | XL | Retired | Size lines belong to PO. |
| 30 | XXL | Retired | Size lines belong to PO. |
| 31 | F | Retired | Size lines belong to PO. |
| 32 | Qty Purchased | `qty_purchased` | Stock quantity from matching submitted PO lines. |
| 33 | Cost RMB | `cost_rmb` | Source RMB unit cost. |
| 34 | Cost SAR | Retired |  |
| 35 | T.Cost RMB | Retired |  |
| 36 | T.Cost SAR | Retired |  |
| 37 | Price Level | Retired |  |
| 38 | Suggested Price Auto | Retired |  |
| 39 | Suggested Price | `proposed_price_sar` | Ahmed’s Suggested Price in SAR. |
| 40 | Abo Ahmed Price | `approved_price_sar` | Approved Price in SAR. |
| 41 | Price Changes | Retired |  |
| 42 | Price List | `price_list_status` | Matched, Not Matched, or Pending. |
| 43 | Pricing Status | Retired |  |
| 44 | Last SP | Retired |  |
| 45 | T. Value SAR | `total_value_sar` | Approved else suggested price × received else purchased quantity. |
| 46 | Margin | `margin_pct` | Verified tracker percentage and source. Formula verification pending. |
| 47 | ST% Required | Retired |  |
| 48 | PO | `purchase_order` | Primary PO link. Additional records remain in lifecycle evidence. |
| 49 | Comments | `tracker_comments` |  |
| 50 | Received Qty | `received_qty` | PO received quantity converted to stock units. Linked receipt-only totals are flagged. |
| 51 | Qty | Retired | Use Qty Purchased and Received Qty. |
| 52 | Store Space Eligible | `dispatch_to_all_stores` | Yes means all stores. No means large stores only. Blank means unknown. |

## Dashboard contract

Use read-only Product Lifecycle queries with a stable name cursor. Join the existing stage and evidence children only to the selected parent batch. Never interpret a blank as zero. Keep the existing level-0 and level-1 split. Source amounts, approval, price status, Total Value SAR, and margin are level 1.

Project `name`, `model_code`, `item_year`, `season`, `collection`, `drop`, `planned_display_date`, `item_template`, `set_identifier`, `dispatch_to_all_stores`, `purchase_order`, `po_created`, `receiving`, `qty_purchased`, `received_qty`, `tracker_reconciliation` and `modified`. Project `approved_price_sar`, `proposed_price_sar`, `price_list_status`, `total_value_sar` and `margin_pct` only for authorized dashboard viewers. Quantity, value and margin use nullable decimal text to preserve zero. Show PO Created and Receiving as indicators of linked activity. Treat the derived fields as snapshots from the last Lifecycle save. Pending ERP prices and unresolved quantity scopes stay visible. Read additional PO and receipt IDs from existing evidence, subject to the viewer’s ERP permissions.

## Migration and Demo

### Item Card valuation readiness

Keep the saved `valuation_readiness_status`, `valuation_readiness_detail`, and
`valuation_readiness_checked_at` together on dashboard lists. Blank status on an
older record means unchecked. A match in these saved fields describes the last
Lifecycle save. For a current selected-model check, use a server-only GET to
`/api/method/marina_custom_apps.marina_custom_apps.doctype.product_lifecycle.valuation.get_valuation_readiness`
with `model_code`. The response message contains `status`, `detail`, and
`checked_at`. Do not make one live verification call per dashboard row.

In Desk, open Intake, then Item Card Valuation Rate. A user with level-1 write
access can select Valuation Import Confirmed for All Enabled Variants and save.
For a verified batch, an authorized integration can set
`valuation_import_confirmed` to `1` through the standard Product Lifecycle
update API for each model covered by the import log. The optional import log
reference identifies the confirming run. Reconfirm coverage when enabled
variants change.

`Matched` means ready under the existing dashboard contract. A confirmed
import or a readable positive Item Card rate for every enabled variant makes
the model ready. Missing, zero, masked, or partially visible rates leave the
check `Pending` unless the import is confirmed. Older snapshots may contain
`Not Matched` until recalculated. This signal measures valuation readiness.
Cost reconciliation, landed-cost validation, and ledger accuracy are outside
its scope. Desk recomputes on open and saves a snapshot when the record is saved.

Sync additive fields and reuse existing fieldnames for renamed fields. Mood Board changes from Link to Data and preserves its stored string. Keep retired fields and the historic size DocType hidden or out of the workflow. Do not delete columns or child rows. No backfill or cross-DocType write runs. Reconcile the tracker by exact Item Code before any approved import. Review multiple-PO scopes, amendments, mixed stock units, and receipt-only totals. Preserve tracked approvals, timestamps and evidence.

In Demo, save code and Image alone, then replace the active Image. Verify exact related set, display date, and blank/Yes/No dispatch eligibility. Compare a draft PO, a submitted PO with known zero received, two matched submitted POs, and a receipt with an unrelated PO line. Verify matched, differing, missing and overlapping Standard Selling SAR rates. Check that the hidden legacy size rows survive an unrelated edit. Confirm the current Margin formula and input basis before automating it. The tracker stays in use.

### Current ERP selling-price readiness

Use `GET /api/method/marina_custom_apps.marina_custom_apps.doctype.product_lifecycle.tracker.get_selling_price_readiness` with `model_codes` as a JSON array of 1 to 50 exact Product Lifecycle model codes. Run it from the dashboard server in bounded batches for regular refreshes. The result contains the ERP site date and a status, explanation and Item Price evidence IDs for each readable requested model. Access requires the relevant Lifecycle, approved-price field, Item and Item Price read permissions. If any required ERP records are inaccessible or the result cannot establish the complete scope, the check returns Pending without evidence.

Matched requires exactly one eligible current Standard Selling SAR record at stock UOM for every enabled exact variant, and every rate must equal the positive approved SAR price. Missing, ambiguous and invalid records remain Pending, including two overlapping records with the same rate. Not Matched means a complete unambiguous set exists but at least one rate differs. A date window is inclusive at both ends. Customer, supplier, batch and packing-unit prices are outside this comparison.

The Price List field stores a snapshot on the ordinary Lifecycle save. The GET method recomputes actual ERP evidence without saving the Lifecycle or Item Prices and ignores the planned effective date and workflow-stage flags. Display it as “ERP Price Readiness” in the dashboard. Keep the ERP Price Upload workflow stage separately for operational approval, prelaunch timing and planned-date evidence.
