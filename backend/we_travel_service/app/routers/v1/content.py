from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List

from ...db_config import get_db
from ... import schemas
from ...crud import BlogPostCRUD, CmsPageCRUD, CmsSectionItemCRUD, CmsFormCRUD
from ...middleware.auth import get_current_user, require_admin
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
    if update_data.get("is_published") and not post.published_at:
        update_data["published_at"] = datetime.utcnow()
    return BlogPostCRUD.update(db, post, update_data)


# ─── CMS Pages (generic page/section content, e.g. homepage hero) ─────
@router.get("/pages", response_model=List[schemas.CmsPageResponse])
def list_cms_pages(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return CmsPageCRUD.get_all(db)


@router.get("/pages/{slug}", response_model=schemas.CmsPageResponse)
def get_cms_page(slug: str, db: Session = Depends(get_db)):
    page = CmsPageCRUD.get_by_slug(db, slug)
    if not page:
        raise HTTPException(status_code=404, detail="Page not found")
    return page


@router.put("/pages/{slug}/sections/{section_key}", response_model=schemas.CmsSectionResponse)
def upsert_cms_section(
    slug: str,
    section_key: str,
    data: schemas.CmsSectionUpsert,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    page = CmsPageCRUD.get_or_create(db, slug)
    return CmsPageCRUD.upsert_section(db, page, section_key, data.model_dump(exclude_none=True))


# ─── CMS Section Items (repeatable rows within a section — marquee
# phrases, tiles, links, discount tiers, etc.) ─────────────────────
@router.post("/pages/{slug}/sections/{section_key}/items", response_model=schemas.CmsSectionItemResponse, status_code=201)
def create_cms_section_item(
    slug: str,
    section_key: str,
    data: schemas.CmsSectionItemUpsert,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    page = CmsPageCRUD.get_or_create(db, slug)
    section = CmsPageCRUD.get_or_create_section(db, page, section_key)
    return CmsSectionItemCRUD.create(db, section.id, data.model_dump(exclude_none=True))


@router.put("/pages/{slug}/sections/{section_key}/items/{item_id}", response_model=schemas.CmsSectionItemResponse)
def update_cms_section_item(
    slug: str,
    section_key: str,
    item_id: str,
    data: schemas.CmsSectionItemUpsert,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    item = CmsSectionItemCRUD.get_by_id(db, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    return CmsSectionItemCRUD.update(db, item, data.model_dump(exclude_none=True))


@router.delete("/pages/{slug}/sections/{section_key}/items/{item_id}", status_code=204)
def delete_cms_section_item(
    slug: str,
    section_key: str,
    item_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    item = CmsSectionItemCRUD.get_by_id(db, item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    CmsSectionItemCRUD.delete(db, item)


# ─── CMS Forms (dynamic form builder — admin can add/edit/delete/reorder
# fields on the Trips site's contact/newsletter forms without a code change) ──
@router.get("/forms", response_model=List[schemas.CmsFormResponse])
def list_cms_forms(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return CmsFormCRUD.get_all(db)


@router.get("/forms/{form_key}", response_model=schemas.CmsFormResponse)
def get_cms_form(form_key: str, db: Session = Depends(get_db)):
    form = CmsFormCRUD.get_by_key(db, form_key)
    if not form:
        raise HTTPException(status_code=404, detail="Form not found")
    return form


@router.post("/forms/{form_key}/fields", response_model=schemas.CmsFormFieldResponse, status_code=201)
def create_cms_form_field(
    form_key: str,
    data: schemas.CmsFormFieldUpsert,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    if not data.name or not data.label:
        raise HTTPException(status_code=422, detail="name and label are required")
    form = CmsFormCRUD.get_or_create(db, form_key)
    return CmsFormCRUD.create_field(db, form, data.model_dump(exclude_none=True))


@router.put("/forms/{form_key}/fields/{field_id}", response_model=schemas.CmsFormFieldResponse)
def update_cms_form_field(
    form_key: str,
    field_id: str,
    data: schemas.CmsFormFieldUpsert,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    field = CmsFormCRUD.get_field(db, field_id)
    if not field:
        raise HTTPException(status_code=404, detail="Field not found")
    return CmsFormCRUD.update_field(db, field, data.model_dump(exclude_none=True))


@router.delete("/forms/{form_key}/fields/{field_id}", status_code=204)
def delete_cms_form_field(
    form_key: str,
    field_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    field = CmsFormCRUD.get_field(db, field_id)
    if not field:
        raise HTTPException(status_code=404, detail="Field not found")
    CmsFormCRUD.delete_field(db, field)
