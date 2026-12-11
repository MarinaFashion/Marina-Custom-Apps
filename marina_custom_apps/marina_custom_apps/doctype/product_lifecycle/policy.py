"""Validation policy shared by the Desk controller and local tests."""

RETIRED_PRICE_STAGE = "Magento Price Upload"

DEPENDENCIES = {
    "PO Intake": (),
    "Initial ME-QR": ("PO Intake",),
    "QR Handoff": ("Initial ME-QR",),
    "Classification": ("PO Intake",),
    "ERP Item": ("Classification",),
    "ERP PO": ("ERP Item",),
    "Production": ("PO Intake",),
    "Samples": ("PO Intake",),
    "Photography": ("PO Intake",),
    "Shipping Documents": ("Production",),
    "Physical Receipt": ("ERP PO", "Shipping Documents"),
    "Purchase Invoice": ("ERP PO",),
    "Landed Cost": ("Physical Receipt", "Purchase Invoice"),
    "Approved Price": ("Landed Cost",),
    "Magento Data": ("ERP Item", "Classification", "Photography"),
    "ERP Price Upload": ("Approved Price", "ERP Item"),
    "Magento Catalog": ("Magento Data", "Approved Price"),
    "Magento Price Upload": ("Magento Catalog", "Approved Price"),
    "Final QR Redirect": ("Initial ME-QR", "Magento Catalog"),
    "Distribution": ("Physical Receipt",),
    "Display": ("Distribution", "ERP Price Upload", "Magento Data", "Final QR Redirect"),
}

PRELAUNCH = {"Magento Data", "ERP Price Upload", "Magento Catalog", "Magento Price Upload", "Final QR Redirect"}
OPTIONAL = {"Landed Cost"}
STATUSES = {"Unknown", "Recorded", "Verified", "Blocked", "Not applicable"}

NATIVE_EVIDENCE = {
    "ERP Item": "Item",
    "ERP PO": "Purchase Order",
    "Physical Receipt": "Purchase Receipt",
    "Purchase Invoice": "Purchase Invoice",
    "Landed Cost": "Landed Cost Voucher",
    "ERP Price Upload": "Item Price",
    "Distribution": "Stock Entry",
}
DESIGN_EVIDENCE = {
    "PO Intake", "Classification", "Production", "Samples", "Photography",
    "Shipping Documents", "Magento Data",
}


def validate_stage(name, status, reason, references, status_by_stage, approval, launch, today):
    if status not in STATUSES:
        raise ValueError(f"Invalid status for {name}.")
    if status in {"Blocked", "Not applicable"} and not (reason and reason.strip()):
        raise ValueError(f"{name} requires a decision or exception reason.")
    if status == "Not applicable" and name not in OPTIONAL:
        raise ValueError(f"{name} cannot be skipped.")
    if status not in {"Recorded", "Verified"}:
        return
    if not references:
        raise ValueError(f"{name} requires dated evidence.")
    if status != "Verified":
        return
    for required in DEPENDENCIES[name]:
        if status_by_stage[required] != "Verified" and not (
            required in OPTIONAL and status_by_stage[required] == "Not applicable"
        ):
            raise ValueError(f"{name} requires {required} to be verified.")
    if name == "Approved Price" and not approval:
        raise ValueError("Approved Price requires a positive SAR amount and approval reference.")
    if name in PRELAUNCH:
        opens, drop = launch
        if not opens or not drop or opens >= drop or today < opens:
            raise ValueError(f"{name} requires an open pre-launch window before the first seasonal drop.")
    if name == "Display" and launch[1] and today < launch[1]:
        raise ValueError("Verify actual display on or after the first seasonal drop.")
    if name in NATIVE_EVIDENCE and NATIVE_EVIDENCE[name] not in references:
        raise ValueError(f"{name} requires a linked {NATIVE_EVIDENCE[name]} record.")
