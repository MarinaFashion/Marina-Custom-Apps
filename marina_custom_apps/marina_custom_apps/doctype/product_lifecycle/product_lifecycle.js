frappe.ui.form.on("Product Lifecycle", {
    onload(frm) {
        remember_design_code(frm);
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
        return show_valuation_readiness(frm);
    },
});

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
