// Keep the stock Image View cards and controls, with a full-garment thumbnail.
if (!document.getElementById("product-lifecycle-image-view-style")) {
    const style = document.createElement("style");
    style.id = "product-lifecycle-image-view-style";
    style.textContent = '.image-view-container a[href^="/app/product-lifecycle/"] .image-field img {' +
        ' width: 100%; height: 100%; object-fit: contain; object-position: center; background: white; }';
    document.head.appendChild(style);
}
