from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import Optional

from ...db_config import get_db
from ... import schemas
from ...crud import ItineraryDocCRUD
from ...middleware.auth import get_current_user, get_optional_user, require_staff, is_staff_user
from ...models import User

router = APIRouter()


def _fmt(db: Session, doc, lang: Optional[str] = None) -> dict:
    owner = doc.owner
    owner_name = owner.full_name if owner else None
    if owner_name:
        initial = owner_name[0].upper()
    elif owner:
        initial = owner.email[0].upper()
    else:
        initial = "?"
    raw_status = doc.status.value if hasattr(doc.status, "value") else str(doc.status or "Draft")
    status_str = raw_status.capitalize() if raw_status else "Draft"
    item = {
        "id": doc.id,
        "name": doc.name,
        "customer_name": doc.customer_name,
        "status": status_str,
        "owner_id": doc.owner_id,
        "owner_name": owner_name,
        "owner_initial": initial,
        "start_date": doc.start_date.isoformat() if doc.start_date else None,
        "end_date": doc.end_date.isoformat() if doc.end_date else None,
        "description": doc.description,
        "customer_email": doc.customer_email,
        "category": doc.category,
        "trip_id": getattr(doc, "trip_id", None),
        "currency": getattr(doc, "currency", "EUR") or "EUR",
        "feedback_data": getattr(doc, "feedback_data", None),
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
        "updated_at": doc.updated_at.isoformat() if doc.updated_at else None,
    }
    if lang:
        from ...utils.translator import translate_itinerary_doc
        item = translate_itinerary_doc(db, item, lang)
    return item


@router.get("")
def list_docs(
    search: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    skip: int = 0,
    limit: int = 200,
    lang: Optional[str] = Query(None),
    translate: bool = Query(True, description="false = return the stored (source-language) texts; the builder edits these"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    docs = ItineraryDocCRUD.get_all(
        db, category=category, status=status, search=search, skip=skip, limit=limit
    )
    return [_fmt(db, d, lang if translate else None) for d in docs]


@router.post("", status_code=201)
def create_doc(
    data: schemas.ItineraryDocCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    doc = ItineraryDocCRUD.create(db, data.model_dump(), current_user.id)
    if doc.status == "Shared" and doc.customer_email:
        try:
            from ...services import EmailService
            subject = f"Your Itinerary: {doc.name} is ready for approval"
            body = f"""
            <html>
            <body style="font-family: Arial, sans-serif; color: #333; line-height: 1.6;">
              <h2 style="color: #0EA5B7;">Hello {doc.customer_name or 'Traveler'},</h2>
              <p>We have created a travel itinerary proposal for you! Here are the details:</p>
              <div style="background-color: #F9FAFB; border: 1px solid #E5E7EB; border-radius: 8px; padding: 20px; margin: 20px 0;">
                <h3 style="margin-top: 0; color: #111827;">{doc.name}</h3>
                <p style="font-weight: bold; color: #F97316;">Status: Ready for Approval</p>
                <div style="white-space: pre-wrap; font-size: 14px; color: #4B5563;">
                  {doc.description or 'No content details provided yet.'}
                </div>
              </div>
              <p>Please review these details and let us know if you approve this draft or if you would like any modifications!</p>
              <p>Warm regards,<br/><strong>Artchitectours Travel Team</strong></p>
            </body>
            </html>
            """
            EmailService._send(to=doc.customer_email, subject=subject, body=body)
        except Exception as e:
            print(f"Failed to send email notification during creation: {e}")
    return _fmt(db, doc)


@router.get("/{doc_id}")
def get_doc(
    doc_id: str,
    lang: Optional[str] = Query(None),
    translate: bool = Query(True, description="false = stored source texts (the builder loads and saves these; "
                                              "machine-translated output is only for traveller views)"),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    doc = ItineraryDocCRUD.get_by_id(db, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Itinerary not found")
    return _fmt(db, doc, lang if translate else None)


@router.post("/{doc_id}/feedback")
def add_feedback(
    doc_id: str,
    feedback_item: dict,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    doc = ItineraryDocCRUD.get_by_id(db, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Itinerary not found")
    import json
    fb = []
    if doc.feedback_data:
        try:
            fb = json.loads(doc.feedback_data) if isinstance(doc.feedback_data, str) else doc.feedback_data
            if not isinstance(fb, list):
                fb = []
        except Exception:
            fb = []
    fb.insert(0, feedback_item)
    doc.feedback_data = json.dumps(fb)
    db.commit()
    db.refresh(doc)
    return {"status": "ok", "feedback": fb}


@router.put("/{doc_id}")
def update_doc(
    doc_id: str,
    data: schemas.ItineraryDocUpdate,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_user),
):
    doc = ItineraryDocCRUD.get_by_id(db, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Itinerary not found")
    
    update_data = data.model_dump(exclude_none=True)
    # Customers (and anonymous visitors of a shared itinerary) may only leave
    # feedback; editing needs an Admin Portal login (client feedback 27/10 B1).
    if not current_user or not is_staff_user(current_user):
        # Public clients can update feedback_data only
        if set(update_data.keys()) <= {"feedback_data"}:
            doc = ItineraryDocCRUD.update(db, doc, update_data)
            return _fmt(db, doc)
        raise HTTPException(status_code=401, detail="Authentication required to modify itinerary")

    old_status = doc.status
    doc = ItineraryDocCRUD.update(db, doc, update_data)
    
    status_changed_to_shared = (doc.status == "Shared" and old_status != "Shared")
    if (status_changed_to_shared or (doc.status == "Shared" and data.customer_email)) and doc.customer_email:
        try:
            from ...services import EmailService
            subject = f"Your Itinerary: {doc.name} is ready for approval"
            body = f"""
            <html>
            <body style="font-family: Arial, sans-serif; color: #333; line-height: 1.6;">
              <h2 style="color: #0EA5B7;">Hello {doc.customer_name or 'Traveler'},</h2>
              <p>We have updated/shared a travel itinerary proposal for you! Here are the details:</p>
              <div style="background-color: #F9FAFB; border: 1px solid #E5E7EB; border-radius: 8px; padding: 20px; margin: 20px 0;">
                <h3 style="margin-top: 0; color: #111827;">{doc.name}</h3>
                <p style="font-weight: bold; color: #F97316;">Status: Ready for Approval</p>
                <div style="white-space: pre-wrap; font-size: 14px; color: #4B5563;">
                  {doc.description or 'No content details provided yet.'}
                </div>
              </div>
              <p>Please review these details and let us know if you approve this draft or if you would like any modifications!</p>
              <p>Warm regards,<br/><strong>Artchitectours Travel Team</strong></p>
            </body>
            </html>
            """
            EmailService._send(to=doc.customer_email, subject=subject, body=body)
        except Exception as e:
            print(f"Failed to send email notification during update: {e}")
            
    return _fmt(db, doc)


@router.delete("/{doc_id}", status_code=204)
def delete_doc(
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    doc = ItineraryDocCRUD.get_by_id(db, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Itinerary not found")
    ItineraryDocCRUD.delete(db, doc)


@router.post("/{doc_id}/duplicate", status_code=201)
def duplicate_doc(
    doc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    doc = ItineraryDocCRUD.get_by_id(db, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Itinerary not found")
    new_doc = ItineraryDocCRUD.duplicate(db, doc)
    return _fmt(db, new_doc)


@router.post("/extract-site")
def extract_site_info(
    data: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_staff),
):
    url = (data.get("url") or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="URL is required")

    import urllib.request
    import urllib.parse
    import re
    import html as html_lib
    import ssl

    # 1. Immediate query param extraction (e.g. google.com/imgres?imgurl=..., bing image URLs)
    try:
        parsed_in = urllib.parse.urlparse(url)
        qs_in = urllib.parse.parse_qs(parsed_in.query)
        for param in ["imgurl", "image_url", "mediaurl", "img_url"]:
            if param in qs_in and qs_in[param]:
                cand = qs_in[param][0].strip()
                if any(ext in cand.lower() for ext in [".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".svg"]) or cand.startswith("http"):
                    return {
                        "title": "",
                        "description": "",
                        "images": [cand],
                        "url": cand,
                        "success": True
                    }
    except Exception:
        pass

    # 2. Check for direct image URLs
    parsed = urllib.parse.urlparse(url)
    clean_path = parsed.path.lower()
    is_direct_img = any(clean_path.endswith(ext) for ext in [".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".svg"]) or \
                    any(d in url.lower() for d in ["unsplash.com", "wikimedia.org", "cloudinary.com", "images.", "/uploads/"])
    if is_direct_img:
        return {
            "title": "",
            "description": "",
            "images": [url],
            "url": url,
            "success": True
        }

    fetch_url = url
    if not fetch_url.startswith("http://") and not fetch_url.startswith("https://"):
        fetch_url = "https://" + fetch_url

    images = []
    title = ""
    description = ""
    address = ""
    phone = ""

    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE

        req = urllib.request.Request(
            fetch_url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9"
            }
        )
        with urllib.request.urlopen(req, timeout=10, context=ctx) as resp:
            final_url = resp.geturl()
            ct = resp.headers.get("Content-Type", "").lower()
            if "image/" in ct:
                images.append(final_url)
            html_bytes = resp.read(500000)
            html = html_bytes.decode("utf-8", errors="ignore")

        # Check if redirected URL has imgurl parameter (e.g. share.google -> google.com/imgres?imgurl=...)
        try:
            parsed_final = urllib.parse.urlparse(final_url)
            qs_final = urllib.parse.parse_qs(parsed_final.query)
            for param in ["imgurl", "image_url", "mediaurl", "img_url"]:
                if param in qs_final and qs_final[param]:
                    cand = qs_final[param][0].strip()
                    if (any(ext in cand.lower() for ext in [".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".svg"]) or cand.startswith("http")) and cand not in images:
                        images.append(cand)
        except Exception:
            pass

        # Extract title from HTML
        tm = re.search(r"<title[^>]*>([^<]+)</title>", html, re.I)
        if tm:
            title = html_lib.unescape(tm.group(1).strip())

        # Extract description from meta tags
        dm = re.search(r'<meta[^>]+(?:name|property)=["\'](?:description|og:description)["\'][^>]+content=["\']([^"\']+)["\']', html, re.I)
        if not dm:
            dm = re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:name|property)=["\'](?:description|og:description)["\']', html, re.I)
        if dm:
            description = html_lib.unescape(dm.group(1).strip())

        # Extract og:image / twitter:image
        for m in re.finditer(r'<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\'][^>]+content=["\']([^"\']+)["\']', html, re.I):
            cand = html_lib.unescape(m.group(1).strip())
            cand_full = urllib.parse.urljoin(final_url, cand)
            if cand_full.startswith("http") and cand_full not in images:
                images.append(cand_full)

        for m in re.finditer(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\']', html, re.I):
            cand = html_lib.unescape(m.group(1).strip())
            cand_full = urllib.parse.urljoin(final_url, cand)
            if cand_full.startswith("http") and cand_full not in images:
                images.append(cand_full)

        # Extract standard img tags
        for m in re.finditer(r'<img[^>]+(?:data-src|data-original|data-lazy-src|src)=["\']([^"\']+)["\']', html, re.I):
            cand_src = html_lib.unescape(m.group(1).strip())
            if " " in cand_src:
                cand_src = cand_src.split(" ")[0].strip()
            if cand_src.startswith("data:image/") and len(cand_src) < 200:
                continue
            cand_full = urllib.parse.urljoin(final_url, cand_src)
            if cand_full.startswith("http") and not any(x in cand_full.lower() for x in ["logo", "icon", "tracker", "1x1", "pixel", "badge", "avatar"]):
                if cand_full not in images:
                    images.append(cand_full)
            if len(images) >= 6:
                break
    except Exception as e:
        print(f"Failed to scrape website {url}: {e}")

    # Fallback to direct url ONLY if the url is a real image URL
    if not images and any(ext in url.lower() for ext in [".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".svg"]):
        images = [url]

    return {
        "title": title,
        "description": description,
        "address": address,
        "phone": phone,
        "website": fetch_url,
        "images": images,
        "url": fetch_url,
        "success": True
    }
