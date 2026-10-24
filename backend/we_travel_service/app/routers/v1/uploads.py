import io
import os
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, Request
from PIL import Image, ImageOps

from ...config import settings
from ... import schemas
from ... import media_storage
from ...middleware.auth import get_current_user
from ...models import User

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

# GIF is excluded — most GIFs on this site are animated, and re-encoding through
# Pillow would flatten them to a single frame.
OPTIMIZABLE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
MAX_DIMENSION = 2400
JPEG_QUALITY = 82
WEBP_QUALITY = 82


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


@router.post("", response_model=schemas.FileUploadResponse, status_code=201)
async def upload_file(
    request: Request,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
):
    ext = os.path.splitext(file.filename or "")[1].lower()
    
    # Check mime type or file extension fallback
    if file.content_type not in ALLOWED_TYPES and ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"File type '{file.content_type}' with extension '{ext}' not allowed. Allowed extensions: {', '.join(ALLOWED_EXTENSIONS)}",
        )

    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    contents = await file.read()
    if len(contents) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds {settings.MAX_UPLOAD_SIZE_MB}MB limit.",
        )

    if ext in OPTIMIZABLE_EXTENSIONS:
        contents = optimize_image(contents, ext)

    host = request.headers.get("host", "localhost:8000")
    is_local = host.startswith("localhost") or host.startswith("127.0.0.1")
    # Trust X-Forwarded-Proto when the reverse proxy sets it; otherwise default to https
    # for any non-local host. Silently defaulting to http here bakes a permanently
    # insecure URL into the database the moment a file is uploaded, since this URL is
    # stored as-is rather than recomputed later.
    proto = request.headers.get("x-forwarded-proto", "http" if is_local else "https")

    # Cloudinary when configured (survives container redeploys), local disk otherwise.
    url = media_storage.store_bytes(contents, ext, host=host, proto=proto)
    return schemas.FileUploadResponse(filename=os.path.basename(url.split("?")[0]), url=url, size=len(contents))

