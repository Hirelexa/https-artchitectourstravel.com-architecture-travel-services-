"""Persistent media storage for CMS uploads.

Why this exists: uploads used to be written only to a local ``uploads/`` dir.
On the containerised EC2 deploy that directory is not guaranteed to survive an
image redeploy, so every deploy "lost" the hero videos/images. When Cloudinary
credentials are configured (see ``config.Settings``) files are pushed to
Cloudinary instead and the DB stores a permanent ``https://res.cloudinary.com``
URL. Without credentials we fall back to the old local-disk behaviour so local
dev keeps working unchanged.

It also centralises *deletion* so that when an admin swaps a hero video the
previous file is removed (Cloudinary ``destroy`` or local ``os.remove``) instead
of piling up as orphaned media.
"""

import logging
import os
import re
import uuid

from .config import settings

log = logging.getLogger(__name__)

_configured = False


def cloudinary_enabled() -> bool:
    return bool(
        settings.CLOUDINARY_CLOUD_NAME
        and settings.CLOUDINARY_API_KEY
        and settings.CLOUDINARY_API_SECRET
    )


def _ensure_configured():
    global _configured
    if _configured:
        return
    import cloudinary

    cloudinary.config(
        cloud_name=settings.CLOUDINARY_CLOUD_NAME,
        api_key=settings.CLOUDINARY_API_KEY,
        api_secret=settings.CLOUDINARY_API_SECRET,
        secure=True,
    )
    _configured = True


def _first_header_value(value: str) -> str:
    """``X-Forwarded-*`` headers can be a comma list when several proxies are
    chained ("https, http"); the first value is the client-facing one."""
    return (value or "").split(",")[0].strip()


def public_origin(request) -> str:
    """Origin (scheme://host) under which files stored on local disk are served.

    Order: ``PUBLIC_BASE_URL`` (set it in production, e.g.
    ``https://api.example.com``) → ``X-Forwarded-Proto``/``X-Forwarded-Host``
    → ``Host``. A non-local host defaults to https, and a plain-http forwarded
    proto is upgraded to https when the browser that called us is on an https
    page (it could not have called an http API from there: mixed content),
    because the stored URL is used as-is by the https admin and traveller pages.
    """
    if settings.PUBLIC_BASE_URL:
        return settings.PUBLIC_BASE_URL.strip().rstrip("/")
    headers = request.headers
    host = _first_header_value(headers.get("x-forwarded-host", "")) or headers.get("host", "localhost:8000")
    is_local = host.startswith("localhost") or host.startswith("127.0.0.1") or host.startswith("[::1]")
    proto = _first_header_value(headers.get("x-forwarded-proto", "")).lower() or ("http" if is_local else "https")
    if proto not in ("http", "https"):
        proto = "http" if is_local else "https"
    origin_hdr = (headers.get("origin") or headers.get("referer") or "").lower()
    if proto == "http" and not is_local and origin_hdr.startswith("https://"):
        proto = "https"
    return f"{proto}://{host}"


def local_url(unique_name: str, origin: str) -> str:
    return f"{origin.rstrip('/')}/uploads/{unique_name}"


def list_local_files():
    """(name, size, mtime) of every file in UPLOAD_DIR, newest first (legacy uploads)."""
    upload_dir = settings.UPLOAD_DIR
    out = []
    try:
        for entry in os.scandir(upload_dir):
            if entry.is_file() and not entry.name.startswith("."):
                st = entry.stat()
                out.append((entry.name, st.st_size, st.st_mtime))
    except FileNotFoundError:
        return []
    out.sort(key=lambda t: t[2], reverse=True)
    return out


def store_bytes(contents: bytes, ext: str, *, host: str = "", proto: str = "", origin: str = "") -> str:
    """Persist ``contents`` and return a public URL that survives redeploys.

    ``ext`` is the lowercase file extension incl. leading dot (e.g. ``.mp4``).
    ``origin`` (see :func:`public_origin`) — or the older ``host``/``proto``
    pair — is only used for the local-disk fallback URL.
    """
    if cloudinary_enabled():
        try:
            _ensure_configured()
            import cloudinary.uploader

            # resource_type="auto" lets Cloudinary detect image vs video.
            result = cloudinary.uploader.upload(
                contents,
                resource_type="auto",
                folder=settings.CLOUDINARY_FOLDER,
                public_id=uuid.uuid4().hex,
                overwrite=True,
            )
            return result["secure_url"]
        except Exception as exc:  # noqa: BLE001 - never 500 a save over storage
            log.warning("Cloudinary upload failed, falling back to local disk: %s", exc)

    unique_name = f"{uuid.uuid4().hex}{ext}"
    upload_dir = settings.UPLOAD_DIR
    os.makedirs(upload_dir, exist_ok=True)
    with open(os.path.join(upload_dir, unique_name), "wb") as fh:
        fh.write(contents)
    if settings.PUBLIC_BASE_URL:
        origin = settings.PUBLIC_BASE_URL.strip().rstrip("/")
    return local_url(unique_name, origin or f"{proto}://{host}")


# ── deletion ────────────────────────────────────────────────────────────────

# https://res.cloudinary.com/<cloud>/<resource_type>/upload/<transforms?>/<v123/?><public_id>.<ext>
_CLOUDINARY_RE = re.compile(
    r"https?://res\.cloudinary\.com/[^/]+/(?P<rtype>image|video|raw)/upload/"
    r"(?:[^/]+/)*?(?:v\d+/)?(?P<public_id>.+?)(?:\.[a-zA-Z0-9]+)?$"
)


def delete_by_url(url: str) -> None:
    """Best-effort delete of a previously stored file. Never raises."""
    if not url or not isinstance(url, str):
        return
    try:
        m = _CLOUDINARY_RE.match(url.strip())
        if m:
            if not cloudinary_enabled():
                return
            _ensure_configured()
            import cloudinary.uploader

            cloudinary.uploader.destroy(
                m.group("public_id"),
                resource_type=m.group("rtype"),
                invalidate=True,
            )
            return

        if "/uploads/" in url:
            filename = os.path.basename(url.split("/uploads/", 1)[1].split("?", 1)[0].split("#", 1)[0])
            if filename:
                path = os.path.join(settings.UPLOAD_DIR, filename)
                if os.path.isfile(path):
                    os.remove(path)
    except Exception as exc:  # noqa: BLE001
        log.warning("Failed to delete old media %s: %s", url, exc)
