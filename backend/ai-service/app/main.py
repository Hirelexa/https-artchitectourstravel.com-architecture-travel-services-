import uuid
from fastapi import FastAPI, Depends, HTTPException, status
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import List, Optional
from backend.database import init_db, get_db
from . import models

app = FastAPI(title="AI Search & Conversational Service", version="1.0.0")

@app.on_event("startup")
def startup_event():
    init_db()

class ChatRequest(BaseModel):
    session_id: str
    user_id: Optional[uuid.UUID] = None
    message: str

class DocumentUpload(BaseModel):
    title: str
    source_url: Optional[str] = None
    content: str

class SearchRequest(BaseModel):
    query: str

@app.post("/api/v1/ai/chat")
def ai_chat(request: ChatRequest, db: Session = Depends(get_db)):
    # 1. Fetch or create conversation
    conv = db.query(models.AIConversation).filter(models.AIConversation.session_id == request.session_id).first()
    if not conv:
        conv = models.AIConversation(
            session_id=request.session_id,
            user_id=request.user_id,
            history=[]
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)

    # 2. Update conversation history
    updated_history = list(conv.history)
    updated_history.append({"role": "user", "content": request.message})
    
    # Simple mock response
    ai_response = f"This is a smart travel recommendation response for session: {request.session_id} to query: {request.message}"
    updated_history.append({"role": "assistant", "content": ai_response})
    
    conv.history = updated_history
    db.commit()

    return {"session_id": request.session_id, "response": ai_response, "history": updated_history}

@app.post("/api/v1/ai/knowledge/upload")
def upload_knowledge(doc: DocumentUpload, db: Session = Depends(get_db)):
    # 1. Save knowledge document
    db_doc = models.KnowledgeDocument(
        title=doc.title,
        source_url=doc.source_url,
        content=doc.content
    )
    db.add(db_doc)
    db.commit()
    db.refresh(db_doc)

    # 2. Extract chunk and mock embed creation (e.g. 1536 float elements)
    mock_vector = [0.1] * 1536
    db_emb = models.Embedding(
        chunk_content=doc.content[:500],  # first chunk
        vector_data=mock_vector,
        source_document_id=db_doc.id
    )
    db.add(db_emb)
    db.commit()

    return {"detail": "Knowledge document uploaded and vectors generated", "document_id": db_doc.id}

@app.post("/api/v1/ai/search")
def search_knowledge(request: SearchRequest, db: Session = Depends(get_db)):
    # Search documents using content matches
    results = db.query(models.Embedding).all()
    matches = []
    for r in results:
        if request.query.lower() in r.chunk_content.lower():
            matches.append({
                "chunk": r.chunk_content,
                "document_id": r.source_document_id
            })
    return {"results": matches[:5]}
