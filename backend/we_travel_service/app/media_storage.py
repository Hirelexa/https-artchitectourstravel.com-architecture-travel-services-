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


def store_bytes(contents: bytes, ext: str, *, host: str, proto: str) -> str:
    """Persist ``contents`` and return a public URL that survives redeploys.

    ``ext`` is the lowercase file extension incl. leading dot (e.g. ``.mp4``).
    ``host``/``proto`` are only used for the local-disk fallback URL.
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
    return f"{proto}://{host}/uploads/{unique_name}"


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
