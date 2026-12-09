frappe.listview_settings["Product Lifecycle"] = {
    onload(list) {
        list.page.add_inner_button(__("Gallery"), () => frappe.set_route("product-lifecycle-gallery"));
    },
};
