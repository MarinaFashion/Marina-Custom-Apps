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
    async refresh(frm) {
        frm.get_field("design_code")?.$input?.attr({inputmode: "numeric", pattern: "[0-9]{10}"});
        const sizes = frm.get_field("intake_sizes");
        if (!sizes || !frappe.model.can_write(frm.doctype, frm.docname) && !frm.is_new()) return;
        frm.intake_size_options ??= frappe.call({
            method: "marina_custom_apps.marina_custom_apps.doctype.product_lifecycle.intake.active_intake_sizes",
            type: "GET",
        }).then(response => response.message || [], error => {
            delete frm.intake_size_options;
            throw error;
        });
        const values = await frm.intake_size_options;
        sizes.grid.update_docfield_property("size", "options", ["", ...values].join("\n"));
        sizes.grid.update_docfield_property("size", "ignore_validation", true);
        sizes.grid.refresh();
    },
});

function remember_design_code(frm) {
    if (!frm.is_new()) {
        frm.saved_design_code = {name: frm.doc.name, value: frm.doc.design_code};
    }
}
