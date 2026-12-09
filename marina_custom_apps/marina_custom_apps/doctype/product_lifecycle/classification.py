"""Product Lifecycle observations and their read-only Item Card comparison."""

COVERAGE_OPTIONS = (
    "Unknown", "Not applicable", "Full Coverage", "High Coverage",
    "Moderate Coverage", "Low Coverage", "Minimal Coverage",
)
UNASSESSED = {"", "unknown", "not applicable", "n/a"}

# These fields share a meaning with their Item Card counterparts. Colour is a
# raw colorway label, and a verified alias map is needed to compare it to Color Family.
ITEM_CARD_FIELDS = {
    "product_type": ("item_sub_group", "Product Type"),
    "garment_length": ("custom_item_length", "Garment Length"),
    "sleeve_length": ("sleeve_type", "Sleeve Length"),
    "aesthetic": ("custom_style", "Style / Aesthetic"),
    "primary_occasion": ("custom_occasion", "Primary Occasion"),
    "fabric": ("custom_fabric", "Fabric"),
    "neckline": ("custom_neckline", "Neckline"),
    "fit": ("custom_fit", "Fit"),
}


def normalize(value):
    return " ".join(str(value or "").casefold().split())


def item_card_conflicts(lifecycle, item):
    if item is None:
        return ""
    conflicts = []
    for key, (fieldname, label) in ITEM_CARD_FIELDS.items():
        proposed = normalize(lifecycle.get(f"classification_{key}"))
        if proposed in UNASSESSED:
            continue
        field = item.meta.get_field(fieldname)
        if not field or field.permlevel:
            continue
        existing = normalize(item.get(fieldname))
        if existing not in UNASSESSED and proposed != existing:
            conflicts.append(label)
    return "\n".join(conflicts)
