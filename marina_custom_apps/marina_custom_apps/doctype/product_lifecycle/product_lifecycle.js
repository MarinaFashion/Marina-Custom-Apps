frappe.ui.form.on("Product Lifecycle", {
    async refresh(frm) {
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
