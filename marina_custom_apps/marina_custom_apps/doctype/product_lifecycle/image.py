"""Resolve the URL used by Frappe's standard Image View."""

from urllib.parse import unquote, urlsplit


def lifecycle_image(item_image, fallback):
    return _image_url(item_image) or _image_url(fallback, local_only=True) or ""


def item_has_https_image(value):
    image = _image_url(value)
    if not image:
        return False
    try:
        url = urlsplit(image)
        # Accessing port rejects malformed authorities. No URL is fetched.
        port = url.port
        return (
            url.scheme == "https"
            and bool(url.hostname and url.hostname.strip("."))
            and (port is None or port > 0)
            and not any(char.isspace() or char == "%" for char in url.netloc)
        )
    except ValueError:
        return False


def _image_url(value, *, local_only=False):
    if not isinstance(value, str):
        return None
    value = value.strip()
    decoded = unquote(value)
    if not value or any(ord(char) < 32 or char in '\\<>"' for char in decoded):
        return None
    try:
        url = urlsplit(value)
        if url.scheme or url.netloc:
            if not local_only and url.scheme == "https" and url.hostname and not (url.username or url.password):
                return value
            return None
    except ValueError:
        return None
    path = unquote(url.path)
    if path.startswith(("/files/", "/private/files/")) and not {".", ".."}.intersection(path.split("/")):
        return value
    return None
