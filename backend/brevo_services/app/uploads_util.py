import os
import uuid

from .config import settings

ALLOWED_TYPES = {
    "image/jpeg", "image/png", "image/gif", "image/webp",
    "application/pdf",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def _init_cloudinary() -> bool:
    if settings.CLOUDINARY_CLOUD_NAME and settings.CLOUDINARY_API_KEY and settings.CLOUDINARY_API_SECRET:
        import cloudinary
        cloudinary.config(
            cloud_name=settings.CLOUDINARY_CLOUD_NAME,
            api_key=settings.CLOUDINARY_API_KEY,
            api_secret=settings.CLOUDINARY_API_SECRET,
            secure=True,
        )
        return True
    return False


def save_upload(contents: bytes, original_filename: str, content_type: str) -> dict:
    """Saves an uploaded file (Cloudinary if configured, else local disk under
    UPLOAD_DIR served at /uploads) and returns {filename, url, size}."""
    if _init_cloudinary():
        try:
            import cloudinary.uploader
            resource_type = "image" if content_type.startswith("image/") else "raw"
            result = cloudinary.uploader.upload(
                contents,
                resource_type=resource_type,
                folder="brevo_services",
                public_id=uuid.uuid4().hex,
                overwrite=False,
            )
            return {
                "filename": result.get("public_id", original_filename),
                "url": result.get("secure_url", ""),
                "size": len(contents),
            }
        except Exception as e:
            print(f"[Uploads] Cloudinary upload failed, falling back to local disk: {e}")

    ext = os.path.splitext(original_filename or "")[1].lower()
    unique_name = f"{uuid.uuid4().hex}{ext}"
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    file_path = os.path.join(settings.UPLOAD_DIR, unique_name)
    with open(file_path, "wb") as f:
        f.write(contents)
    url = f"{settings.APP_URL}/brevo/uploads/{unique_name}"
    return {"filename": unique_name, "url": url, "size": len(contents)}
