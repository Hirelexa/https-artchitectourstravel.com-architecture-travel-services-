from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List

from ...db_config import get_db
from ... import schemas
from ...crud import BlogPostCRUD, CmsPageCRUD, CmsSectionItemCRUD, CmsFormCRUD
from ...middleware.auth import get_current_user, require_admin, get_optional_user
from ...models import User

router = APIRouter()


# ─── Blog Posts ──────────────────────────────────────────
@router.post("/posts", response_model=schemas.BlogPostResponse, status_code=201)
def create_post(
    data: schemas.BlogPostCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    from datetime import datetime
    post_data = data.model_dump()
    post_data["author_id"] = current_user.id
    if data.is_published:
        post_data["published_at"] = datetime.utcnow()
    return BlogPostCRUD.create(db, post_data)


@router.get("/posts", response_model=List[schemas.BlogPostResponse])
def list_posts(skip: int = 0, limit: int = 100, db: Session = Depends(get_db)):
    return BlogPostCRUD.get_all(db, skip=skip, limit=limit)


@router.get("/posts/{slug}", response_model=schemas.BlogPostResponse)
def get_post(slug: str, db: Session = Depends(get_db)):
    post = BlogPostCRUD.get_by_slug(db, slug)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    return post


@router.put("/posts/{slug}", response_model=schemas.BlogPostResponse)
def update_post(
    slug: str,
    data: schemas.BlogPostUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    from datetime import datetime
    post = BlogPostCRUD.get_by_slug(db, slug)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    update_data = data.model_dump(exclude_none=True)
    new_slug = (update_data.get("slug") or "").strip()
    if new_slug and new_slug != post.slug:
        if BlogPostCRUD.get_by_slug(db, new_slug):
            raise HTTPException(status_code=409, detail="Another post already uses this URL slug")
    elif "slug" in update_data:
        update_data.pop("slug")
    if update_data.get("is_published") and not post.published_at:
        update_data["published_at"] = datetime.utcnow()
    return BlogPostCRUD.update(db, post, update_data)


@router.delete("/posts/{slug}", status_code=204)
def delete_post(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    post = BlogPostCRUD.get_by_slug(db, slug)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    db.delete(post)
    db.commit()


# ─── CMS Pages (generic page/section content, e.g. homepage hero) ─────
SYSTEM_PAGES = {
    "home", "trips", "club", "services", "about", "contact",
    "global-header", "global-footer", "calendar", "discounts",
    "tailor-made", "workshops", "talks", "csr", "events", "tour-packages",
    # Client feedback 05/12: the Trips-site redirect list (C4, written by the
    # backend on slug changes) and the per-URL SEO overrides (C5). Reading them
    # before anything was saved returns an empty page instead of a 404, and
    # they cannot be deleted from the custom pages list.
    "url-redirects", "seo",
}

@router.get("/pages", response_model=List[schemas.CmsPageResponse])
def list_cms_pages(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return CmsPageCRUD.get_all(db)


@router.post("/pages", response_model=schemas.CmsPageResponse, status_code=201)
def create_cms_page(
    data: schemas.CmsPageCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    try:
        page = CmsPageCRUD.create(db, data.model_dump())
        from ...crud import get_translated_page_dict
        return get_translated_page_dict(db, page, "ENG")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/pages/{slug}", response_model=schemas.CmsPageResponse)
def get_cms_page(slug: str, lang: str = "ENG", db: Session = Depends(get_db)):
    page = CmsPageCRUD.get_by_slug(db, slug)
    if not page:
        if slug.lower() in SYSTEM_PAGES:
            page = CmsPageCRUD.get_or_create(db, slug.lower())
        else:
            raise HTTPException(status_code=404, detail="Page not found")
    from ...crud import get_translated_page_dict
    return get_translated_page_dict(db, page, lang)


@router.put("/pages/{slug}", response_model=schemas.CmsPageResponse)
def update_cms_page(
    slug: str,
    data: schemas.CmsPageUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    page = CmsPageCRUD.get_by_slug(db, slug)
    if not page:
        raise HTTPException(status_code=404, detail="Page not found")
    try:
        page = CmsPageCRUD.update(db, page, data.model_dump(exclude_none=True))
        from ...crud import get_translated_page_dict
        return get_translated_page_dict(db, page, "ENG")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/pages/{slug}", status_code=204)
def delete_cms_page(
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    if slug.lower() in SYSTEM_PAGES:
        raise HTTPException(status_code=400, detail=f"Cannot delete system page '{slug}'")
    page = CmsPageCRUD.get_by_slug(db, slug)
    if not page:
        raise HTTPException(status_code=404, detail="Page not found")
    CmsPageCRUD.delete(db, page)


# PUT /pages/{slug}/sections/{section_key} (upsert a section) is registered
# AFTER the item routes below: its section_key may contain "/" (SEO sections
# are keyed "path:/trips/..." — client feedback 05/12 C5) and uvicorn decodes
# %2F before routing, so it uses the greedy {section_key:path} converter, which
# must not swallow the .../items URLs.


# ─── CMS Section Items (repeatable rows within a section — marquee
# phrases, tiles, links, discount tiers, etc.) ─────────────────────
@router.post("/pages/{slug}/sections/{section_key}/items", response_model=schemas.CmsSectionItemResponse, status_code=201)
def create_cms_section_item(
    slug: str,
    section_key: str,
    data: schemas.CmsSectionItemUpsert,
    lang: str = "ENG",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_optional_user),
):
    page = CmsPageCRUD.get_or_create(db, slug)
    section = CmsPageCRUD.get_or_create_section(db, page, section_key)
    return CmsSectionItemCRUD.create(db, section.id, data.model_dump(exclude_none=True), lang)


@router.put("/pages/{slug}/sections/{section_key}/items/{item_id}", response_model=schemas.CmsSectionItemResponse)
def update_cms_section_item(
    slug: str,
    section_key: str,
    item_id: str,
    data: schemas.CmsSectionItemUpsert,
    lang: str = "ENG",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_optional_user),
):
    item = CmsSectionItemCRUD.get_by_id(db, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    return CmsSectionItemCRUD.update(db, item, data.model_dump(exclude_none=True), lang)


@router.delete("/pages/{slug}/sections/{section_key}/items/{item_id}", status_code=204)
def delete_cms_section_item(
    slug: str,
    section_key: str,
    item_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_optional_user),
):
    item = CmsSectionItemCRUD.get_by_id(db, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    CmsSectionItemCRUD.delete(db, item)


@router.put("/pages/{slug}/sections/{section_key:path}", response_model=schemas.CmsSectionResponse)
def upsert_cms_section(
    slug: str,
    section_key: str,
    data: schemas.CmsSectionUpsert,
    lang: str = "ENG",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_optional_user),
):
    page = CmsPageCRUD.get_or_create(db, slug)
    return CmsPageCRUD.upsert_section(db, page, section_key, data.model_dump(exclude_none=True), lang)


# ─── CMS Forms (dynamic form builder — admin can add/edit/delete/reorder
# fields on the Trips site's contact/newsletter forms without a code change) ──
@router.get("/forms", response_model=List[schemas.CmsFormResponse])
def list_cms_forms(lang: str = "ENG", db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    from ...crud import list_decoupled_forms
    return list_decoupled_forms(db, lang)


@router.get("/forms/{form_key}", response_model=schemas.CmsFormResponse)
def get_cms_form(form_key: str, lang: str = "ENG", db: Session = Depends(get_db)):
    from ...crud import get_decoupled_form
    form = get_decoupled_form(db, form_key, lang)
    if not form:
        raise HTTPException(status_code=404, detail="Form not found")
    return form


@router.put("/forms/{form_key}", response_model=schemas.CmsFormResponse)
def update_cms_form(
    form_key: str,
    data: schemas.CmsFormUpdate,
    lang: str = "ENG",
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    from ...crud import update_decoupled_form
    form = update_decoupled_form(db, form_key, data.model_dump(exclude_none=True), lang)
    if not form:
        raise HTTPException(status_code=404, detail="Form not found")
    return form


@router.post("/forms/{form_key}/fields", response_model=schemas.CmsFormFieldResponse, status_code=201)
def create_cms_form_field(
    form_key: str,
    data: schemas.CmsFormFieldUpsert,
    lang: str = "ENG",
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    if not data.name or not data.label:
        raise HTTPException(status_code=422, detail="name and label are required")
    from ...crud import create_decoupled_field
    field = create_decoupled_field(db, form_key, data.model_dump(exclude_none=True), lang)
    if not field:
        raise HTTPException(status_code=404, detail="Form not found")
    return field


@router.put("/forms/{form_key}/fields/{field_id}", response_model=schemas.CmsFormFieldResponse)
def update_cms_form_field(
    form_key: str,
    field_id: str,
    data: schemas.CmsFormFieldUpsert,
    lang: str = "ENG",
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    from ...crud import update_decoupled_field
    field = update_decoupled_field(db, form_key, field_id, data.model_dump(exclude_none=True), lang)
    if not field:
        raise HTTPException(status_code=404, detail="Field not found")
    return field


@router.delete("/forms/{form_key}/fields/{field_id}", status_code=204)
def delete_cms_form_field(
    form_key: str,
    field_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    from ...crud import delete_decoupled_field
    success = delete_decoupled_field(db, form_key, field_id)
    if not success:
        raise HTTPException(status_code=404, detail="Field not found")

