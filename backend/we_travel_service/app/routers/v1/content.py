from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List

from ...db_config import get_db
from ... import schemas
from ...crud import PageCRUD, BlogPostCRUD
from ...middleware.auth import get_current_user, require_admin
from ...models import User

router = APIRouter()


# ─── Pages ───────────────────────────────────────────────
@router.post("/pages", response_model=schemas.PageResponse, status_code=201)
def create_page(
    data: schemas.PageCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    page_data = data.model_dump()
    page_data["created_by"] = current_user.id
    return PageCRUD.create(db, page_data)


@router.get("/pages", response_model=List[schemas.PageResponse])
def list_pages(skip: int = 0, limit: int = 100, db: Session = Depends(get_db)):
    return PageCRUD.get_all(db, skip=skip, limit=limit)


@router.get("/pages/{slug}", response_model=schemas.PageResponse)
def get_page(slug: str, db: Session = Depends(get_db)):
    page = PageCRUD.get_by_slug(db, slug)
    if not page:
        raise HTTPException(status_code=404, detail="Page not found")
    return page


@router.put("/pages/{slug}", response_model=schemas.PageResponse)
def update_page(
    slug: str,
    data: schemas.PageUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    page = PageCRUD.get_by_slug(db, slug)
    if not page:
        raise HTTPException(status_code=404, detail="Page not found")
    return PageCRUD.update(db, page, data.model_dump(exclude_none=True))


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
