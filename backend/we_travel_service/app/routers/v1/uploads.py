import os
import uuid
import cloudinary
import cloudinary.uploader
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException

from ...config import settings
from ... import schemas
from ...middleware.auth import get_current_user
from ...models import User

router = APIRouter()

ALLOWED_TYPES = {
    "image/jpeg", "image/png", "image/gif", "image/webp",
    "application/pdf",
}


def _init_cloudinary():
    if settings.CLOUDINARY_CLOUD_NAME and settings.CLOUDINARY_API_KEY and settings.CLOUDINARY_API_SECRET:
        cloudinary.config(
            cloud_name=settings.CLOUDINARY_CLOUD_NAME,
            api_key=settings.CLOUDINARY_API_KEY,
            api_secret=settings.CLOUDINARY_API_SECRET,
            secure=True,
        )
        return True
    return False


@router.post("", response_model=schemas.FileUploadResponse, status_code=201)
async def upload_file(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
):
    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"File type '{file.content_type}' not allowed.",
        )

    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    contents = await file.read()
    if len(contents) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds {settings.MAX_UPLOAD_SIZE_MB}MB limit.",
        )

    use_cloudinary = _init_cloudinary()

    if use_cloudinary:
        try:
            resource_type = "raw" if file.content_type == "application/pdf" else "image"
            result = cloudinary.uploader.upload(
                contents,
                resource_type=resource_type,
                folder="artchitectours",
                public_id=uuid.uuid4().hex,
                overwrite=False,
            )
            return schemas.FileUploadResponse(
                filename=result.get("public_id", ""),
                url=result.get("secure_url", ""),
                size=len(contents),
            )
        except Exception:
            pass  # fall through to local storage

    if True:
        ext = os.path.splitext(file.filename or "")[1].lower()
        unique_name = f"{uuid.uuid4().hex}{ext}"
        upload_dir = settings.UPLOAD_DIR
        os.makedirs(upload_dir, exist_ok=True)
        file_path = os.path.join(upload_dir, unique_name)
        with open(file_path, "wb") as f:
            f.write(contents)
        url = f"{settings.APP_URL}/uploads/{unique_name}"
        return schemas.FileUploadResponse(filename=unique_name, url=url, size=len(contents))
