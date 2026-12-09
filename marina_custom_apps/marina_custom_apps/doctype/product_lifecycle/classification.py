"""Product Lifecycle observations and their read-only Item Card comparison."""

COVERAGE_OPTIONS = (
    "Unknown", "Not applicable", "Full Coverage", "High Coverage",
    "Moderate Coverage", "Low Coverage", "Minimal Coverage",
)
UNASSESSED = {"", "unknown", "not applicable", "n/a"}

# Canonical values from the Dictionary tab of Marina_Item_Intelligence_2025_2027.xlsx.
# Workbook row classifications remain preliminary.
WORKBOOK_OPTIONS = {
    "garment_length": (
        "Above knee",
        "Ankle",
        "Asymmetric",
        "Crop",
        "Full length",
        "Hip",
        "Knee",
        "Maxi",
        "Midi",
        "Mixed / uncertain",
        "Mixed length",
        "Waist",
    ),
    "sleeve_length": (
        "Asymmetric",
        "Cape",
        "Elbow / 3/4",
        "Halter",
        "Long",
        "Off shoulder",
        "Short",
        "Sleeveless",
        "Strapless",
        "Straps",
    ),
    "neckline": (
        "Asymmetric",
        "Boat",
        "Collared",
        "Cowl",
        "Halter",
        "High neck",
        "Lapel",
        "Off shoulder",
        "Open front",
        "Round",
        "Scoop",
        "Square",
        "Straight",
        "Strapless",
        "Sweetheart",
        "V-neck",
    ),
    "silhouette": (
        "A-line",
        "Boxy",
        "Column",
        "Fit and flare",
        "Fitted",
        "Flared",
        "Loose / Relaxed",
        "Mermaid",
        "Peplum",
        "Regular",
        "Shift",
        "Straight",
        "Tailored",
        "Tapered",
        "Wide leg",
        "Wrap",
    ),
    "pattern": (
        "Abstract",
        "Check",
        "Color block",
        "Floral",
        "Ornamental",
        "Polka dot",
        "Small motif",
        "Solid",
        "Stripe",
        "Subtle texture",
    ),
    "occasion_hypothesis": (
        "Casual / Workwear",
        "Day Occasion",
        "Day Occasion / Event",
        "Day Occasion / Workwear",
        "Evening / Event",
    ),
    "source_confidence": ("High", "Medium", "Low"),
    "source_review_flag": ("Review", "Ready for review"),
}
ITEM_CARD_ALIASES = {
    "garment_length": {"mini":"Above knee"},
    "neckline": {"v":"V-neck","collar":"Collared","high":"High neck","one shoulder":"Asymmetric"},
    "sleeve_length": {"one shoulder":"Asymmetric"},
}

# These fields share a meaning with their Item Card counterparts. Colour is a
# raw colorway label, and a verified alias map is needed to compare it to Color Family.
ITEM_CARD_FIELDS = {
    "customer_positioning": ("age_group", "Age / Customer Positioning"),
    "product_type": ("item_sub_group", "Product Type"),
    "garment_length": ("custom_item_length", "Garment Length"),
    "sleeve_length": ("sleeve_type", "Sleeve Length"),
    "aesthetic": ("custom_style", "Style / Aesthetic"),
    "primary_occasion": ("custom_occasion", "Primary Occasion"),
    "fabric": ("custom_fabric", "Fabric"),
    "neckline": ("custom_neckline", "Neckline"),
    "fit": ("custom_fit", "Fit"),
    "aesthetic_boldness": ("dress_type", "Item Card Style / Boldness"),
    "color_category": ("custom_color_category_", "Item Card Color Category"),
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
        existing = normalize(ITEM_CARD_ALIASES.get(key, {}).get(existing, existing))
        if existing not in UNASSESSED and proposed != existing:
            conflicts.append(label)
    return "\n".join(conflicts)
