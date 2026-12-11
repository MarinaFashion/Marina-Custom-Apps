# Product Lifecycle management baseline

The 11 December 2026 baseline records management's decision to close tracking for selected stages of the exact audited Product Lifecycle records. Eligibility uses the saved exact model, Year, Season, and Drop from the audit. New records and unimported tracker entries are outside this baseline. Nothing runs on migration. For preview and apply, an authorized site administrator must install the approved dataset as `private/product_lifecycle_management_baseline.json` in the site directory. The service verifies its checksum. Keep the exact roster and known-hold details in the private site file.

| Scope | Stages | Tracking disposition |
| --- | --- | --- |
| All audited models | PO Intake, Initial ME-QR, QR Handoff, Production, Samples, Photography, Shipping Documents, Purchase Invoice, Landed Cost, ERP Price Upload | Management Confirmed |
| Audited models before Ramadan 2027 | Magento Data, Magento Catalog, Final QR Redirect, Distribution, Display | Historical Closed / Not Tracked |
| Audited Ramadan 2027 Drop 01 models | Distribution | Plan Ready Only |

Treat Plan Ready Only as approval of the plan. Submitted Material Requests and transfers into final stores still need their own evidence. A management confirmation for ERP Price Upload has no bearing on current Standard Selling price matches. Classification, ERP Item, ERP PO, Physical Receipt and Approved Price retain their workflow state. Ramadan 2027 Magento Data, Magento Catalog, Final QR Redirect and Display remain active. Distribution also remains active for later-drop Ramadan 2027 models.

The baseline respects live blocked stages, exception reasons, retained evidence and changed Status or scope. Operational holds recorded in the private baseline remain actionable. Normal Desk saves reopen a disposition if qualifying scope changes, evidence arrives or an operational exception is recorded. Explicit reopening records a separate reason, reviewer and timestamp. Closure fields capture the date of the management decision and the disposition action. Workflow review dates and original source evidence are preserved.

## Preview, apply and dashboard projection

Methods are under `marina_custom_apps.marina_custom_apps.doctype.product_lifecycle.history`.

- `POST preview_historical_disposition` is read-only. Send `entries` containing at most 200 distinct model-stage requests. A close request contains `model_code`, `stage`, `action: "close"`, `year`, `season`, `expected_status: "Unknown"` and `reason`.
- `POST reconcile_historical_disposition` takes the same accepted batch. It requires the System Manager role and normal parent write permission. It validates under lock, writes disposition metadata and updates parent modification metadata for refresh. A repeat request returns Unchanged. A `reopen` request needs the exact model and stage plus the reason. Re-closing a reopened stage requires a fresh `operational_review` rationale.
- `GET get_stage_dispositions` accepts `model_codes` as up to 50 exact codes. Use its per-stage `tracking` and `workflow_status` together. Count Pending and Action required as actionable. Display Recorded, Verified and Not applicable separately. Management Confirmed, Historical Closed / Not Tracked and Plan Ready Only have distinct labels.

Existing Magento Price Upload workflow rows and evidence remain on historical record detail. New records have 20 active stages. The readiness projection excludes the retired Magento Price Upload stage from every model and uses Magento Data for the relevant Display dependency.

The private audit was replayed offline. Check the live preview before applying because later evidence and exceptions can change an individual decision. Demo acceptance should cover read and write permissions, preservation of original evidence, reopen and retry, and distinction between plan readiness and executed transfer.
