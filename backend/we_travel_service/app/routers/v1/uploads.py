import io
import json
import logging
import os
import time
from typing import Optional

from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, Request, Query
from PIL import Image, ImageOps
from pydantic import BaseModel
from sqlalchemy import or_, text
from sqlalchemy.orm import Session

from ...config import settings
from ... import media_storage
from ...db_config import get_db
from ...middleware.auth import get_current_user, require_staff
from ...models import User, MediaAsset, Trip, Destination, BlogPost

log = logging.getLogger(__name__)

router = APIRouter()

ALLOWED_TYPES = {
    "image/jpeg", "image/jpg", "image/pjpeg", "image/png", "image/x-png", "image/gif", "image/webp",
    "application/pdf",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-powerpoint",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "text/plain", "text/csv", "application/csv",
    "video/mp4", "video/quicktime", "video/x-msvideo", "video/webm", "video/ogg", "video/mpeg",
}

ALLOWED_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".pdf",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".csv",
    ".mp4", ".mov", ".avi", ".webm", ".mkv", ".ogg", ".mpeg", ".mpg"
}

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".svg"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".webm", ".mkv", ".ogg", ".mpeg", ".mpg"}
DOCUMENT_EXTENSIONS = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".csv"}
HEIC_EXTENSIONS = {".heic", ".heif"}
HEIC_TYPES = {"image/heic", "image/heif", "image/heic-sequence", "image/heif-sequence"}

# GIF is excluded — most GIFs on this site are animated, and re-encoding through
# Pillow would flatten them to a single frame.
OPTIMIZABLE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
MAX_DIMENSION = 2400
JPEG_QUALITY = 82
WEBP_QUALITY = 82


def _heic_supported() -> bool:
    try:
        import pillow_heif  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def kind_for(ext: str, content_type: Optional[str] = None) -> str:
    ext = (ext or "").lower()
    ct = (content_type or "").lower()
    if ext in IMAGE_EXTENSIONS or ct.startswith("image/"):
        return "image"
    if ext in VIDEO_EXTENSIONS or ct.startswith("video/"):
        return "video"
    if ext in DOCUMENT_EXTENSIONS:
        return "document"
    return "file"


def optimize_image(contents: bytes, ext: str) -> bytes:
    """Downscale oversized images and re-encode them, so CMS uploads (often
    straight off a camera/export at several MB) don't ship at full size. Falls
    back to the original bytes on any decode/encode failure — a bad upload
    should never 500, it should just skip optimization."""
    try:
        img = Image.open(io.BytesIO(contents))
        img.load()
    except Exception:
        return contents

    try:
        img = ImageOps.exif_transpose(img) or img

        if max(img.size) > MAX_DIMENSION:
            img.thumbnail((MAX_DIMENSION, MAX_DIMENSION), Image.LANCZOS)

        buffer = io.BytesIO()
        if ext in (".jpg", ".jpeg"):
            if img.mode in ("RGBA", "P", "CMYK"):
                img = img.convert("RGB")
            img.save(buffer, format="JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True)
        elif ext == ".png":
            img.save(buffer, format="PNG", optimize=True)
        elif ext == ".webp":
            img.save(buffer, format="WEBP", quality=WEBP_QUALITY, method=6)
        else:
            return contents

        optimized = buffer.getvalue()
        # Only keep the re-encode if it's actually smaller — a tiny/already-compressed
        # source image can re-encode larger.
        return optimized if len(optimized) < len(contents) else contents
    except Exception:
        return contents


def _heic_to_jpeg(contents: bytes) -> Optional[bytes]:
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
        img = Image.open(io.BytesIO(contents))
        img = ImageOps.exif_transpose(img) or img
        buffer = io.BytesIO()
        img.convert("RGB").save(buffer, format="JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True)
        return buffer.getvalue()
    except Exception as exc:  # noqa: BLE001
        log.warning("HEIC conversion failed: %s", exc)
        return None


def _image_size(contents: bytes):
    try:
        img = Image.open(io.BytesIO(contents))
        return int(img.size[0]), int(img.size[1])
    except Exception:  # noqa: BLE001
        return None, None


class UploadResponse(BaseModel):
    filename: str
    url: str
    size: int
    id: Optional[str] = None
    original_name: Optional[str] = None
    content_type: Optional[str] = None
    kind: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None


@router.get("/limits")
def upload_limits():
    """Size/type limits the admin UI states and checks before uploading."""
    return {
        "max_upload_mb": settings.MAX_UPLOAD_SIZE_MB,
        "max_image_mb": min(settings.MAX_IMAGE_UPLOAD_MB, settings.MAX_UPLOAD_SIZE_MB),
        "image_extensions": sorted(e for e in ALLOWED_EXTENSIONS if e in IMAGE_EXTENSIONS),
        "document_extensions": sorted(DOCUMENT_EXTENSIONS),
        "heic_supported": _heic_supported(),
    }


@router.post("", response_model=UploadResponse, status_code=201)
async def upload_file(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    original_name = file.filename or ""
    ext = os.path.splitext(original_name)[1].lower()
    content_type = (file.content_type or "").lower()

    is_heic = ext in HEIC_EXTENSIONS or content_type in HEIC_TYPES
    if is_heic and not _heic_supported():
        raise HTTPException(
            status_code=415,
            detail="HEIC/HEIF photos (iPhone) can't be shown in web browsers. Export the photo as JPEG or PNG "
                   "(iPhone: Settings → Camera → Formats → Most Compatible) and upload it again.",
        )

    # Check mime type or file extension fallback
    if not is_heic and content_type not in ALLOWED_TYPES and ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"File type '{file.content_type}' with extension '{ext}' not allowed. Allowed extensions: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    kind = "image" if is_heic else kind_for(ext, content_type)
    max_mb = min(settings.MAX_IMAGE_UPLOAD_MB, settings.MAX_UPLOAD_SIZE_MB) if kind == "image" else settings.MAX_UPLOAD_SIZE_MB
    contents = await file.read()
    if len(contents) > max_mb * 1024 * 1024:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds the {max_mb} MB limit for {'images' if kind == 'image' else 'files'}.",
        )

    if is_heic:
        converted = _heic_to_jpeg(contents)
        if converted is None:
            raise HTTPException(status_code=415, detail="This HEIC photo could not be converted. Export it as JPEG and upload it again.")
        contents, ext, content_type = converted, ".jpg", "image/jpeg"

    if ext in OPTIMIZABLE_EXTENSIONS:
        contents = optimize_image(contents, ext)

    width = height = None
    if kind == "image" and ext != ".svg":
        width, height = _image_size(contents)

    # Cloudinary when configured (survives container redeploys), local disk otherwise.
    # The local URL is https on https deployments (PUBLIC_BASE_URL / X-Forwarded-Proto).
    url = media_storage.store_bytes(contents, ext, origin=media_storage.public_origin(request))

    asset_id = None
    try:
        asset = MediaAsset(
            url=url,
            filename=original_name or os.path.basename(url.split("?")[0]),
            content_type=content_type or None,
            kind=kind,
            size=len(contents),
            width=width,
            height=height,
            uploaded_by=getattr(current_user, "id", None),
        )
        db.add(asset)
        db.commit()
        asset_id = asset.id
    except Exception as exc:  # noqa: BLE001 - the file is stored; never fail the upload over the index
        db.rollback()
        log.warning("Could not record media asset for %s: %s", url, exc)

    return UploadResponse(
        filename=os.path.basename(url.split("?")[0]),
        url=url,
        size=len(contents),
        id=asset_id,
        original_name=original_name or None,
        content_type=content_type or None,
        kind=kind,
        width=width,
        height=height,
    )


def _page_args(page: int, page_size: int):
    page = max(1, int(page or 1))
    page_size = max(1, min(100, int(page_size or 40)))
    return page, page_size, (page - 1) * page_size


@router.get("/media")
def list_media(
    request: Request,
    search: Optional[str] = Query(None),
    kind: Optional[str] = Query(None, description="image | document | video | file"),
    page: int = Query(1),
    page_size: int = Query(40),
    include_legacy: bool = Query(True, description="Also list files in UPLOAD_DIR uploaded before the media table existed"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Media library: every file uploaded through POST /upload, newest first,
    then the legacy files found in UPLOAD_DIR (paged together)."""
    page, page_size, offset = _page_args(page, page_size)
    q = db.query(MediaAsset)
    if kind:
        q = q.filter(MediaAsset.kind == kind)
    term = (search or "").strip()
    if term:
        like = f"%{term}%"
        q = q.filter(or_(MediaAsset.filename.ilike(like), MediaAsset.url.ilike(like)))
    total_media = q.count()

    items = []
    if offset < total_media:
        rows = q.order_by(MediaAsset.created_at.desc()).offset(offset).limit(page_size).all()
        for r in rows:
            items.append({
                "id": r.id,
                "url": r.url,
                "filename": r.filename,
                "content_type": r.content_type,
                "kind": r.kind,
                "size": r.size,
                "width": r.width,
                "height": r.height,
                "uploaded_by": r.uploaded_by,
                "uploaded_by_name": (r.uploader.full_name or r.uploader.email) if r.uploader else None,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "source": "media",
            })

    legacy = []
    if include_legacy:
        known = {os.path.basename((u or "").split("?")[0]) for (u,) in db.query(MediaAsset.url).all()}
        origin = media_storage.public_origin(request)
        for name, size, mtime in media_storage.list_local_files():
            if name in known:
                continue
            ext = os.path.splitext(name)[1].lower()
            k = kind_for(ext)
            if kind and k != kind:
                continue
            if term and term.lower() not in name.lower():
                continue
            legacy.append({
                "id": None,
                "url": media_storage.local_url(name, origin),
                "filename": name,
                "content_type": None,
                "kind": k,
                "size": size,
                "width": None,
                "height": None,
                "uploaded_by": None,
                "uploaded_by_name": None,
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(mtime)),
                "source": "legacy",
            })

    if len(items) < page_size and include_legacy:
        legacy_offset = max(0, offset - total_media)
        items.extend(legacy[legacy_offset: legacy_offset + (page_size - len(items))])

    total = total_media + len(legacy)
    return {"items": items, "total": total, "page": page, "page_size": page_size, "has_more": offset + len(items) < total}


# ── Website images ───────────────────────────────────────────────────────────
_WEBSITE_CACHE = {"at": 0.0, "items": []}
_WEBSITE_TTL = 120  # seconds


def _is_web_url(url) -> bool:
    return isinstance(url, str) and url.strip().lower().startswith(("http://", "https://"))


def _collect_website_images(db: Session) -> list:
    items = []
    seen = set()

    def add(url, title, source, source_label):
        url = (url or "").strip()
        if not _is_web_url(url) or url in seen:
            return
        seen.add(url)
        items.append({"url": url, "title": title or "", "source": source, "source_label": source_label})

    try:
        for trip in db.query(Trip).order_by(Trip.updated_at.desc().nullslast(), Trip.created_at.desc()).all():
            title = trip.title or trip.destination or "Trip"
            add(trip.cover_image, title, "trip", "Trip cover")
            try:
                meta = json.loads(trip.trip_metadata) if trip.trip_metadata else {}
            except Exception:  # noqa: BLE001
                meta = {}
            if isinstance(meta, dict):
                for g in meta.get("galleryItems") or []:
                    if isinstance(g, dict):
                        add(g.get("url"), g.get("caption") or title, "trip_gallery", f"Trip gallery · {title}")
                for url in meta.get("gallery") or []:
                    add(url, title, "trip_gallery", f"Trip gallery · {title}")
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        log.warning("website images: trips failed: %s", exc)

    try:
        for d in db.query(Destination).order_by(Destination.name).all():
            label = ", ".join(x for x in (d.name, d.country) if x) or "Destination"
            add(d.cover_image, label, "destination", "Destination cover")
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        log.warning("website images: destinations failed: %s", exc)

    try:
        for b in db.query(BlogPost).order_by(BlogPost.created_at.desc()).limit(500).all():
            add(b.cover_image, b.title, "blog", "Blog post")
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        log.warning("website images: blog posts failed: %s", exc)

    # Tours website CMS (schema "tours" in the same database on Postgres).
    tours_queries = [
        ("SELECT image_url, name FROM tours.destinations WHERE image_url IS NOT NULL", "tours_destination", "Tours site · destination"),
        ("SELECT image_url, COALESCE(title, section_key) FROM tours.cms_sections WHERE image_url IS NOT NULL", "tours_cms", "Tours site · page section"),
        ("SELECT image_url, title FROM tours.cms_section_items WHERE image_url IS NOT NULL", "tours_cms", "Tours site · page item"),
    ]
    for sql, source, label in tours_queries:
        try:
            with db.begin_nested():
                for url, title in db.execute(text(sql)).fetchall():
                    add(url, title, source, label)
        except Exception as exc:  # noqa: BLE001 - optional source (SQLite / missing tables)
            log.debug("website images: %s skipped: %s", source, exc)
    try:
        with db.begin_nested():
            for (urls,) in db.execute(text("SELECT image_urls FROM tours.page_galleries WHERE image_urls IS NOT NULL")).fetchall():
                for url in (urls or "").split(","):
                    add(url, "Gallery", "tours_cms", "Tours site · gallery")
    except Exception as exc:  # noqa: BLE001
        log.debug("website images: tours galleries skipped: %s", exc)
    return items


@router.get("/website-images")
def list_website_images(
    search: Optional[str] = Query(None),
    source: Optional[str] = Query(None, description="trip | trip_gallery | destination | blog | tours_destination | tours_cms"),
    page: int = Query(1),
    page_size: int = Query(40),
    refresh: bool = Query(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    """Images already used on the websites (trip covers and galleries,
    destination covers, blog covers, Tours CMS images), for the media picker."""
    page, page_size, offset = _page_args(page, page_size)
    now = time.time()
    if refresh or now - _WEBSITE_CACHE["at"] > _WEBSITE_TTL:
        _WEBSITE_CACHE["items"] = _collect_website_images(db)
        _WEBSITE_CACHE["at"] = now
    items = _WEBSITE_CACHE["items"]
    if source:
        items = [i for i in items if i["source"] == source]
    term = (search or "").strip().lower()
    if term:
        items = [i for i in items if term in (i["title"] or "").lower() or term in i["url"].lower() or term in i["source_label"].lower()]
    total = len(items)
    page_items = items[offset: offset + page_size]
    return {"items": page_items, "total": total, "page": page, "page_size": page_size, "has_more": offset + len(page_items) < total}
