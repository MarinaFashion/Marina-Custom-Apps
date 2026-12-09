// Copyright (c) Marina Fashion and contributors

frappe.ui.form.on("Product Lifecycle", {
    refresh(frm) {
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
        return render_model_photo(frm);
    },
    item_template: render_model_photo,
    classification_photo: render_model_photo,
});

async function render_model_photo(frm) {
    const field = frm.get_field("classification_photo_preview");
    const wrapper = field?.$wrapper?.get(0);
    if (!wrapper) return;

    const record = frm.doc;
    const item = record.item_template;
    const attachment = record.classification_photo;
    const request = {};
    frm.classification_photo_request = request;
    const fallback = image_url(attachment, true);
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
