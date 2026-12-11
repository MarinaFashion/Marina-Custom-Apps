frappe.ui.form.on("Product Lifecycle", {
    onload(frm) {
        remember_design_code(frm);
        show_active_workflow(frm);
    },
    after_save(frm) {
        remember_design_code(frm);
    },
    validate(frm) {
        const code = frm.doc.design_code;
        const unchanged = !frm.is_new() && frm.saved_design_code?.name === frm.doc.name
            && frm.saved_design_code.value === code;
        if (code != null && code !== "" && !unchanged &&
            (typeof code !== "string" || code.length !== 10 || !/^[0-9]{10}$/.test(code))) {
            frappe.throw(__("Design Code must contain exactly 10 digits (0–9)."));
        }
        const designer = frm.doc.designer;
        const options = frm.get_field("designer").df.options.split("\n");
        if (designer != null && designer !== "" && !options.includes(designer)) {
            frappe.throw(__("Choose a Designer from the list or leave it blank."));
        }
    },
    refresh(frm) {
        frm.get_field("design_code")?.$input?.attr({inputmode: "numeric", pattern: "[0-9]{10}"});
        // The controller validates changed values and allows unchanged legacy text.
        // Prevent the browser control from clearing it on blur.
        for (const field of Object.values(frm.fields_dict)) {
            if (field.df.fieldtype === "Autocomplete" && field.df.fieldname.startsWith("classification_")) {
                field.df.ignore_validation = true;
            }
        }
        frm.page?.sidebar?.find(".sidebar-image").css({
            objectFit: "contain",
            objectPosition: "center",
            backgroundColor: "white",
        });
        show_active_workflow(frm);
        return Promise.all([show_valuation_readiness(frm), render_model_photo(frm), show_item_display(frm)]);
    },
    item_template(frm) {
        return Promise.all([render_model_photo(frm), show_item_display(frm)]);
    },
    intake_picture: render_model_photo,
});

const RETIRED_LIFECYCLE_STAGES = new Set([
    "Production", "Samples", "Photography", "Shipping Documents", "Display", "Magento Price Upload",
]);

function show_active_workflow(frm) {
    for (const field of ["stages", "evidence"]) {
        const grid = frm.get_field(field)?.grid;
        if (!grid || grid.lifecycle_active_only) continue;
        const get_data = grid.get_data.bind(grid);
        // Keep the real child rows in frm.doc for normal Frappe saves.
        grid.get_data = (...args) => (get_data(...args) || [])
            .filter(row => !RETIRED_LIFECYCLE_STAGES.has(row.stage));
        grid.is_sortable = () => false;
        if (field === "stages") {
            grid.cannot_add_rows = true;
            grid.cannot_delete_rows = true;
        } else {
            const stage = grid.get_docfield("stage");
            stage.options = stage.options.split("\n")
                .filter(option => !RETIRED_LIFECYCLE_STAGES.has(option)).join("\n");
            grid.update_docfield_property("stage", "options", stage.options);
        }
        grid.lifecycle_active_only = true;
        grid.refresh();
    }
}

async function show_item_display(frm) {
    const target = frm.get_field("item_display_readiness")?.$wrapper?.get(0);
    if (!target) return;
    const current = frm.doc;
    const template = current.item_template;
    if (!template || frm.is_new() || frm.is_dirty()) {
        target.textContent = template ? __("Save to check Item Card display readiness.") : __("Item Template not linked");
        return;
    }
    const readout = {};
    frm.item_display_request = readout;
    try {
        const {message} = await frappe.call({
            method: "marina_custom_apps.marina_custom_apps.doctype.product_lifecycle.display.get_item_display_readiness",
            args: {model_code: current.name},
            type: "GET",
        });
        if (frm.doc === current && current.item_template === template && frm.item_display_request === readout) {
            target.textContent = __("Item Card display") + " · " + __(message.tracking);
        }
    } catch {
        if (frm.doc === current && current.item_template === template && frm.item_display_request === readout) {
            target.textContent = __("Item Card display status unavailable");
        }
    }
}

async function show_valuation_readiness(frm) {
    const target = frm.get_field("valuation_readiness_preview")?.$wrapper?.get(0);
    if (!target) return;
    const current = frm.doc;
    target.textContent = "";
    if (frm.is_new() || !(current.item_template || current.valuation_import_confirmed)) return;
    target.textContent = __("Checking current ERP valuation readiness…");
    try {
        const {message} = await frappe.call({
            method: "marina_custom_apps.marina_custom_apps.doctype.product_lifecycle.valuation.get_valuation_readiness",
            args: {model_code: current.name},
            type: "GET",
        });
        if (frm.doc === current) target.textContent = message.status + " · " + message.detail;
    } catch {
        if (frm.doc === current) target.textContent = __("Current valuation could not be checked. Saved fields show the last check.");
    }
}

function remember_design_code(frm) {
    if (!frm.is_new()) {
        frm.saved_design_code = {name: frm.doc.name, value: frm.doc.design_code};
    }
}

async function render_model_photo(frm) {
    const field = frm.get_field("classification_photo_preview");
    const wrapper = field?.$wrapper?.get(0);
    if (!wrapper) return;

    const record = frm.doc;
    const item = record.item_template;
    const request = {};
    frm.classification_photo_request = request;
    const fallback = image_url(record.intake_picture, true) || image_url(record.classification_photo, true);
    show_model_photo(wrapper, fallback, null, item ? __("Loading model photograph…") : null);
    if (!item) return;

    frm.classification_photo_cache ??= new Map();
    const cache = frm.classification_photo_cache;
    if (!cache.has(item)) {
        const lookup = frappe.db.get_value("Item", item, "image").then(
            (response) => image_url(response.message?.image),
            () => {
                cache.delete(item);
                return null;
            }
        );
        cache.set(item, lookup);
    }
    const source = await cache.get(item);
    if (frm.doc !== record || frm.classification_photo_request !== request) return;
    show_model_photo(wrapper, source || fallback, source ? fallback : null);
}

function image_url(value, uploaded_only = false) {
    if (!value) return null;
    try {
        const url = new URL(value, window.location.origin);
        if (url.username || url.password || !["https:", "http:"].includes(url.protocol)) {
            return null;
        }
        const local = url.origin === window.location.origin;
        if (uploaded_only && (!local || !/^\/(?:private\/)?files\//.test(url.pathname))) {
            return null;
        }
        if (!local && url.protocol !== "https:") return null;
        return url.href;
    } catch {
        return null;
    }
}

function show_model_photo(wrapper, source, fallback, message) {
    const empty = () => {
        const text = document.createElement("p");
        text.className = "text-muted";
        text.textContent = message || __("No model photograph available.");
        wrapper.replaceChildren(text);
    };
    if (!source) {
        empty();
        return;
    }

    const image = document.createElement("img");
    image.alt = __("Model photograph");
    image.referrerPolicy = "no-referrer";
    image.style.cssText =
        "display:block;width:100%;height:clamp(220px,48vh,480px);object-fit:contain;object-position:center";
    image.addEventListener("error", () => {
        if (wrapper.firstChild !== image) return;
        if (fallback && fallback !== source) {
            show_model_photo(wrapper, fallback);
        } else {
            empty();
        }
    }, { once: true });
    wrapper.replaceChildren(image);
    image.src = source;
}
