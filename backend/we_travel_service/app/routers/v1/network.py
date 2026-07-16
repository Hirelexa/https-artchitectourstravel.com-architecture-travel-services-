from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from typing import List, Optional

from ...db_config import get_db
from ... import schemas
from ...crud import MarketplacePostCRUD, ConnectionRequestCRUD
from ...middleware.auth import get_current_user
from ...models import User, PartnerHub, TrustVerification, ConnectionRequest

router = APIRouter()


# ════════════════════════════════════════
#  PARTNER DIRECTORY
# ════════════════════════════════════════
def _build_partner(db: Session, hub: PartnerHub) -> dict:
    tv = db.query(TrustVerification).filter(TrustVerification.user_id == hub.user_id).first()
    return {
        "id": hub.id,
        "user_id": hub.user_id,
        "business_name": hub.business_name,
        "business_description": hub.business_description,
        "travel_types": hub.travel_types,
        "countries": hub.countries,
        "regions": hub.regions,
        "website_url": hub.website_url,
        "logo_url": hub.logo_url,
        "trust_level": tv.trust_level if tv else 0,
        "review_count": 0,
        "avg_rating": 0.0,
    }


@router.get("/partners", response_model=List[schemas.PartnerDirectoryResponse])
def list_partners(
    search: Optional[str] = Query(None),
    country: Optional[str] = Query(None),
    travel_type: Optional[str] = Query(None),
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = db.query(PartnerHub).filter(PartnerHub.is_visible == True)
    if search:
        query = query.filter(PartnerHub.business_name.ilike(f"%{search}%"))
    if country:
        query = query.filter(PartnerHub.countries.ilike(f"%{country}%"))
    if travel_type:
        query = query.filter(PartnerHub.travel_types.ilike(f"%{travel_type}%"))
    hubs = query.offset(skip).limit(limit).all()
    return [_build_partner(db, hub) for hub in hubs]


@router.get("/partners/{partner_id}", response_model=schemas.PartnerDirectoryResponse)
def get_partner(
    partner_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    hub = db.query(PartnerHub).filter(PartnerHub.id == partner_id, PartnerHub.is_visible == True).first()
    if not hub:
        raise HTTPException(status_code=404, detail="Partner not found")
    return _build_partner(db, hub)


# ════════════════════════════════════════
#  MARKETPLACE POSTS
# ════════════════════════════════════════
@router.get("/marketplace/posts", response_model=List[schemas.MarketplacePostResponse])
def list_marketplace_posts(
    type: Optional[str] = Query(None),
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return MarketplacePostCRUD.get_all(db, type=type, skip=skip, limit=limit)


@router.post("/marketplace/posts", response_model=schemas.MarketplacePostResponse, status_code=201)
def create_marketplace_post(
    data: schemas.MarketplacePostCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return MarketplacePostCRUD.create(db, current_user.id, data.model_dump())


@router.get("/marketplace/posts/{post_id}", response_model=schemas.MarketplacePostResponse)
def get_marketplace_post(
    post_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    post = MarketplacePostCRUD.get_by_id(db, post_id)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    return post


@router.delete("/marketplace/posts/{post_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_marketplace_post(
    post_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    post = MarketplacePostCRUD.get_by_id(db, post_id)
    if not post or post.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Post not found")
    MarketplacePostCRUD.delete(db, post)


@router.post("/marketplace/posts/{post_id}/connect", response_model=schemas.ConnectionRequestResponse, status_code=201)
def connect_via_post(
    post_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    post = MarketplacePostCRUD.get_by_id(db, post_id)
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    if post.user_id == current_user.id:
        raise HTTPException(status_code=400, detail="Cannot connect to your own post")
    conn = ConnectionRequestCRUD.create(db, current_user.id, {
        "to_user_id": post.user_id,
        "post_id": post_id,
    })
    return _enrich_connection(db, conn)


# ════════════════════════════════════════
#  CONNECTION REQUESTS
# ════════════════════════════════════════
def _enrich_connection(db: Session, conn: ConnectionRequest) -> dict:
    from_hub  = db.query(PartnerHub).filter(PartnerHub.user_id == conn.from_user_id).first()
    to_hub    = db.query(PartnerHub).filter(PartnerHub.user_id == conn.to_user_id).first()
    from_user = db.query(User).filter(User.id == conn.from_user_id).first()
    to_user   = db.query(User).filter(User.id == conn.to_user_id).first()
    return {
        "id": conn.id,
        "from_user_id": conn.from_user_id,
        "to_user_id": conn.to_user_id,
        "post_id": conn.post_id,
        "message": conn.message,
        "status": conn.status,
        "created_at": conn.created_at,
        "updated_at": conn.updated_at,
        "from_partner_name": (from_hub.business_name if from_hub else None) or (from_user.full_name if from_user else None),
        "to_partner_name":   (to_hub.business_name   if to_hub   else None) or (to_user.full_name   if to_user   else None),
    }


@router.get("/connections/received", response_model=List[schemas.ConnectionRequestResponse])
def list_received_connections(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    conns = ConnectionRequestCRUD.get_received(db, current_user.id)
    return [_enrich_connection(db, c) for c in conns]


@router.get("/connections/sent", response_model=List[schemas.ConnectionRequestResponse])
def list_sent_connections(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    conns = ConnectionRequestCRUD.get_sent(db, current_user.id)
    return [_enrich_connection(db, c) for c in conns]


@router.post("/connections", response_model=schemas.ConnectionRequestResponse, status_code=201)
def send_connection_request(
    data: schemas.ConnectionRequestCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if data.to_user_id == current_user.id:
        raise HTTPException(status_code=400, detail="Cannot send a connection request to yourself")
    target = db.query(User).filter(User.id == data.to_user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    conn = ConnectionRequestCRUD.create(db, current_user.id, data.model_dump())
    return _enrich_connection(db, conn)


@router.put("/connections/{conn_id}/accept", response_model=schemas.ConnectionRequestResponse)
def accept_connection(
    conn_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    conn = ConnectionRequestCRUD.get_by_id(db, conn_id)
    if not conn or conn.to_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Connection request not found")
    conn = ConnectionRequestCRUD.update(db, conn, {"status": "accepted"})
    return _enrich_connection(db, conn)


@router.put("/connections/{conn_id}/reject", response_model=schemas.ConnectionRequestResponse)
def reject_connection(
    conn_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    conn = ConnectionRequestCRUD.get_by_id(db, conn_id)
    if not conn or conn.to_user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Connection request not found")
    conn = ConnectionRequestCRUD.update(db, conn, {"status": "rejected"})
    return _enrich_connection(db, conn)
