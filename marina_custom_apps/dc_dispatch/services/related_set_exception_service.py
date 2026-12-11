"""Explicit approval for the exact Related Set exceptions in one reviewed workbook."""

import hashlib
import json

import frappe
from frappe.utils import now_datetime
from frappe.utils.file_manager import get_file

from .allocation import related_set_violations, validate_related_sets


def scope(run, rows, violations, content):
    quantities = sorted(
        (row["name"], row["item_code"], row["item_template"], row["store_warehouse"],
         row.get("related_set") or "", int(row.get("final_qty") or 0), int(bool(row.get("exclude"))))
        for row in rows
    )
    return {
        "run": run.name,
        "revision": run.revision,
        "workbook": run.proposal_file,
        "workbook_sha256": hashlib.sha256(content).hexdigest(),
        "allocations_sha256": hashlib.sha256(json.dumps(quantities).encode()).hexdigest(),
        "exceptions": sorted(violations, key=lambda row: (row["related_set"], row["store"])),
    }


def check_related_sets(run, rows, expected_members, content=None):
    violations = related_set_violations(rows, expected_members)
    if not violations:
        return
    approval = run.get("related_set_exception_approval")
    if approval and run.proposal_file and not any(row["unexpected"] for row in violations):
        saved = json.loads(approval)
        if content is None:
            _filename, content = get_file(run.proposal_file)
        if saved["scope"] == scope(run, rows, violations, content):
            frappe.msgprint(
                f"{len(violations)} Related Set exceptions accepted under the recorded approval for this workbook and revision.",
                title="Approved Related Set exceptions", indicator="orange", alert=True,
            )
            return
    frappe.throw("<br>".join(validate_related_sets(rows, expected_members)[:50]))


@frappe.whitelist(methods=["POST"])
def review_related_set_exceptions(run_name, confirmation=None, rationale=None):
    from .excel_service import import_proposal

    frappe.only_for("System Manager")
    run = frappe.get_doc("DC Dispatch Run", run_name, for_update=bool(confirmation))
    run.check_permission("write")
    reviewed = import_proposal(run, preview_exceptions=True)
    violations = reviewed["exceptions"]
    if not violations:
        frappe.throw("The reviewed workbook has no Related Set exceptions.")
    if any(row["unexpected"] for row in violations):
        frappe.throw("A Related Set contains an unexpected model. Fix the source data before importing.")
    token = hashlib.sha256(json.dumps(reviewed, sort_keys=True).encode()).hexdigest()
    if not confirmation:
        return {"token": token, "exceptions": violations, "revision": reviewed["revision"]}
    rationale = (rationale or "").strip()
    if confirmation != token or not rationale:
        frappe.throw("Review the current workbook again and provide an approval rationale.")
    run.related_set_exception_approval = json.dumps({
        "scope": reviewed, "rationale": rationale, "approved_by": frappe.session.user,
        "approved_at": str(now_datetime()),
    }, ensure_ascii=False)
    run.flags.approving_related_set_exceptions = True
    run.save()
    return {"approved": True, "count": len(violations)}
