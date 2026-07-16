from typing import TypeVar, Generic, List, Any
from pydantic import BaseModel

T = TypeVar("T")


class PaginatedResponse(BaseModel, Generic[T]):
    items: List[Any]
    total: int
    skip: int
    limit: int


def paginate(query, skip: int = 0, limit: int = 20) -> dict:
    total = query.count()
    items = query.offset(skip).limit(limit).all()
    return {"items": items, "total": total, "skip": skip, "limit": limit}
