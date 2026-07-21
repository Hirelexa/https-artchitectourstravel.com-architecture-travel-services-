from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List

from ...db_config import get_db
from ... import schemas
from ...crud import AIConversationCRUD
from ...services import AIService
from ...middleware.auth import get_current_user, require_admin
from ...models import User

router = APIRouter()


@router.post("/chat", response_model=schemas.ChatResponse)
def chat(
    data: schemas.ChatRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return AIService.chat(
        db,
        user_id=current_user.id,
        message=data.message,
        conversation_id=data.conversation_id,
    )


@router.get("/conversations", response_model=List[schemas.AIConversationResponse])
def list_conversations(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return AIConversationCRUD.get_by_user(db, current_user.id)


@router.get("/conversations/{conversation_id}", response_model=schemas.AIConversationResponse)
def get_conversation(
    conversation_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    convo = AIConversationCRUD.get_by_id(db, conversation_id)
    if not convo or convo.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return convo


@router.post("/knowledge", response_model=schemas.KnowledgeDocResponse, status_code=201)
def add_knowledge(
    data: schemas.KnowledgeDocCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    return AIService.store_knowledge(db, title=data.title, content=data.content, source=data.source)


@router.get("/knowledge/search")
def search_knowledge(
    q: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    results = AIService.search_knowledge(db, q)
    return [{"id": d.id, "title": d.title, "source": d.source} for d in results]
