import os
from typing import List
import cloudinary
import cloudinary.uploader
from fastapi import UploadFile, HTTPException

# Configure cloudinary using environment variables or fallbacks
cloudinary.config(
    cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME", "dxr2sv2qp"),
    api_key=os.getenv("CLOUDINARY_API_KEY", "539581825255336"),
    api_secret=os.getenv("CLOUDINARY_API_SECRET", "iKtRTYDV1lT_lAvKRa28gIG07Vg"),
    secure=True
)

def upload_image_to_cloudinary(file: UploadFile) -> str:
    """
    Uploads a file object to Cloudinary and returns the secure URL.
    """
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(
            status_code=400, 
            detail=f"Uploaded file '{file.filename}' is not a valid image"
        )
        
    try:
        # Reset file pointer to ensure complete read
        file.file.seek(0)
        result = cloudinary.uploader.upload(
            file.file,
            folder="travel_os/destinations"
        )
        secure_url = result.get("secure_url")
        if not secure_url:
            raise Exception("Cloudinary did not return a secure_url")
        return secure_url
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to upload image '{file.filename}' to Cloudinary: {str(e)}"
        )

def upload_images_to_cloudinary(files: List[UploadFile]) -> List[str]:
    """
    Uploads multiple files to Cloudinary and returns a list of secure URLs.
    """
    urls = []
    for file in files:
        url = upload_image_to_cloudinary(file)
        urls.append(url)
    return urls
