(() => {
    frappe.pages["product-lifecycle-gallery"].on_page_load = function (wrapper) {
        const page = frappe.ui.make_app_page({
            parent: wrapper,
            title: __("Product Lifecycle Gallery"),
            single_column: true,
        });
        page.add_inner_button(__("List View"), () => frappe.set_route("List", "Product Lifecycle", "List"));
        const inputs = Object.fromEntries([
            ["code", __("Model Code Prefix")],
            ["collection", __("Collection")],
            ["drop", __("Drop")],
        ].map(([fieldname, label]) => [
            fieldname, page.add_field({fieldname, label, fieldtype: "Data"}),
        ]));

        const body = page.main.get(0);
        const grid = element("div", "product-lifecycle-gallery");
        const info = element("p", "text-muted");
        info.setAttribute("role", "status");
        const navigation = element("div", "product-lifecycle-gallery-navigation");
        const previous = element("button", "btn btn-default btn-sm", __("Previous"));
        const next = element("button", "btn btn-default btn-sm", __("Next"));
        previous.type = next.type = "button";
        navigation.append(previous, next);
        body.append(info, grid, navigation);

        let filters = {};
        let cursors = [""];
        let nextAfter = null;
        let request = 0;

        async function load(target) {
            const token = ++request;
            info.textContent = __("Loading models…");
            previous.disabled = next.disabled = true;
            grid.replaceChildren();
            try {
                const {message} = await frappe.call({
                    method: "marina_custom_apps.marina_custom_apps.page.product_lifecycle_gallery.product_lifecycle_gallery.get_cards",
                    args: {...filters, after: target.at(-1)},
                    type: "GET",
                });
                if (token !== request) return;
                cursors = target;
                nextAfter = message.next_after;
                grid.replaceChildren(...message.cards.map(make_card));
                info.textContent = message.cards.length
                    ? __("Page {0}", [cursors.length])
                    : __("No models match these filters.");
            } catch {
                if (token !== request) return;
                nextAfter = null;
                info.textContent = __("Gallery could not load. Apply filters to try again.");
            }
            previous.disabled = cursors.length < 2;
            next.disabled = !nextAfter;
        }

        function apply_filters() {
            filters = Object.fromEntries(Object.entries(inputs).map(([key, field]) => [key, field.get_value() || ""]));
            cursors = [""];
            nextAfter = null;
            return load(cursors);
        }

        page.set_primary_action(__("Apply Filters"), apply_filters);
        for (const field of Object.values(inputs)) {
            field.$input.on("keydown", (event) => {
                if (event.key === "Enter") {
                    event.preventDefault();
                    apply_filters();
                }
            });
        }
        previous.addEventListener("click", () => load(cursors.slice(0, -1)));
        next.addEventListener("click", () => load([...cursors, nextAfter]));
        wrapper.refresh_product_lifecycle_gallery = apply_filters;
    };

    frappe.pages["product-lifecycle-gallery"].on_page_show = function (wrapper) {
        wrapper.refresh_product_lifecycle_gallery();
    };

    function make_card(card) {
        const link = element("a", "product-lifecycle-gallery-card");
        link.href = "/app/product-lifecycle/" + encodeURIComponent(card.name);
        const media = element("div", "product-lifecycle-gallery-media");
        const details = element("div", "product-lifecycle-gallery-details");
        const metadata = [card.collection, card.drop].filter(Boolean).join(" · ");
        details.append(element("strong", "", card.name));
        if (metadata) details.append(element("span", "text-muted", metadata));
        if (card.readiness) details.append(element("span", "product-lifecycle-gallery-status", card.readiness));
        link.append(media, details);

        const itemPhoto = safe_photo_url(card.item_photo);
        const fallback = safe_photo_url(card.fallback_photo, true);
        render_photo(media, itemPhoto || fallback, itemPhoto !== fallback ? fallback : null);
        return link;
    }

    function render_photo(media, source, fallback) {
        if (!source) {
            media.replaceChildren(element("span", "text-muted", __("No photograph")));
            return;
        }
        const img = element("img");
        img.alt = "";
        img.loading = "lazy";
        img.referrerPolicy = "no-referrer";
        img.addEventListener("error", () => render_photo(media, fallback, null), {once: true});
        media.replaceChildren(img);
        img.src = source;
    }

    function safe_photo_url(value, uploadedOnly = false) {
        if (!value) return null;
        try {
            const url = new URL(value, window.location.origin);
            if (url.username || url.password) return null;
            if (url.origin === window.location.origin && /^\/(?:private\/)?files\//.test(url.pathname)) {
                return url.href;
            }
            if (!uploadedOnly && url.origin !== window.location.origin && url.protocol === "https:") return url.href;
        } catch {
            return null;
        }
        return null;
    }

    function element(tag, className = "", text = "") {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text) node.textContent = text;
        return node;
    }
})();
