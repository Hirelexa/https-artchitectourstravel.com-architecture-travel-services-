"""
On-the-fly image variants for catalogue / CMS media (SEO audit SEO-12).

Admin uploads are stored and served as the original files (5000-px JPEGs of
several MB each); the public websites rendered them in 300–800 px slots. This
endpoint returns a resized, re-encoded variant and caches it on disk:

    GET /we-travel/api/v1/public/images?src=<url-or-/uploads/path>&w=800&fmt=webp&q=75

Security: only local uploads and the agency's own legacy media hosts are
accepted as sources (no open proxy); widths are snapped to a fixed ladder so
the cache cannot be flooded.
"""
from __future__ import annotations

import hashlib
import io
import os
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Response

from ...config import settings

try:  # Pillow is in requirements.txt; keep the import failure explicit at request time.
    from PIL import Image, ImageOps
except Exception:  # pragma: no cover
    Image = None  # type: ignore
    ImageOps = None  # type: ignore

router = APIRouter()

WIDTH_LADDER = (320, 480, 640, 768, 960, 1200, 1600, 1920)
FORMATS = {"webp": ("WEBP", "image/webp"), "jpeg": ("JPEG", "image/jpeg"), "jpg": ("JPEG", "image/jpeg"), "png": ("PNG", "image/png")}
ALLOWED_REMOTE_HOSTS = {
    "www.artchitectours.com",
    "artchitectours.com",
    "www.artchitectourstravel.com",
    "artchitectourstravel.com",
    "www.artchitectours.es",
    "www.artchitectours.fr",
}
MAX_SOURCE_BYTES = 25 * 1024 * 1024
CACHE_HEADERS = {"Cache-Control": "public, max-age=31536000, immutable"}


def _cache_dir() -> Path:
    d = Path(settings.UPLOAD_DIR) / "_variants"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _local_upload(src: str) -> Optional[Path]:
    if "/uploads/" not in src and not src.startswith("uploads/"):
        return None
    filename = os.path.basename(src.split("/uploads/", 1)[-1].split("?", 1)[0].split("#", 1)[0])
    if not filename or filename.startswith("_"):
        return None
    candidate = (Path(settings.UPLOAD_DIR) / filename).resolve()
    if Path(settings.UPLOAD_DIR).resolve() not in candidate.parents:
        return None
    return candidate if candidate.is_file() else None


def _load_source(src: str) -> bytes:
    local = _local_upload(src)
    if local is not None:
        return local.read_bytes()
    parsed = urllib.parse.urlparse(src)
    if parsed.scheme not in ("http", "https") or parsed.hostname not in ALLOWED_REMOTE_HOSTS:
        raise HTTPException(status_code=400, detail="unsupported image source")
    req = urllib.request.Request(src, headers={"User-Agent": "artchitectours-image-variants/1.0"})
    with urllib.request.urlopen(req, timeout=15) as res:  # noqa: S310 — host allow-listed above
        data = res.read(MAX_SOURCE_BYTES + 1)
    if len(data) > MAX_SOURCE_BYTES:
        raise HTTPException(status_code=413, detail="source image too large")
    return data


@router.get("", summary="Resized image variant")
def image_variant(
    src: str = Query(..., min_length=3, max_length=2048),
    w: int = Query(800, ge=64, le=4000),
    fmt: str = Query("webp"),
    q: int = Query(75, ge=30, le=95),
):
    if Image is None:
        raise HTTPException(status_code=503, detail="image processing unavailable")
    fmt = fmt.lower()
    if fmt not in FORMATS:
        raise HTTPException(status_code=400, detail="unsupported format")
    width = min(WIDTH_LADDER, key=lambda x: abs(x - w))
    pil_format, media_type = FORMATS[fmt]

    key = hashlib.sha1(f"{src}|{width}|{fmt}|{q}".encode("utf-8")).hexdigest()
    cached = _cache_dir() / f"{key}.{fmt}"
    if cached.is_file():
        return Response(cached.read_bytes(), media_type=media_type, headers=CACHE_HEADERS)

    try:
        raw = _load_source(src)
        with Image.open(io.BytesIO(raw)) as img:
            img = ImageOps.exif_transpose(img)
            if pil_format == "JPEG" and img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            elif pil_format == "WEBP" and img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
            img.thumbnail((width, width * 3), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            save_kwargs = {"quality": q, "optimize": True} if pil_format in ("JPEG", "WEBP") else {"optimize": True}
            if pil_format == "WEBP":
                save_kwargs["method"] = 4
            img.save(out, pil_format, **save_kwargs)
            payload = out.getvalue()
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=422, detail=f"cannot process image: {type(exc).__name__}") from exc

    try:
        cached.write_bytes(payload)
    except OSError:
        pass
    return Response(payload, media_type=media_type, headers=CACHE_HEADERS)
