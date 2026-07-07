import uuid
from sqlalchemy import Column, String, Text, DateTime, ARRAY, Float, JSON
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.sql import func
from backend.database import Base

class AIConversation(Base):
    __tablename__ = "ai_conversations"
    __table_args__ = {"schema": "ai"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), nullable=True)
    session_id = Column(String, nullable=False, index=True)
    history = Column(JSON, default=list, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"
    __table_args__ = {"schema": "ai"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title = Column(String, nullable=False)
    source_url = Column(String, nullable=True)
    content = Column(Text, nullable=False)
    uploaded_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

class Embedding(Base):
    __tablename__ = "embeddings"
    __table_args__ = {"schema": "ai"}

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    chunk_content = Column(Text, nullable=False)
    vector_data = Column(ARRAY(Float), nullable=False)  # pgvector representation using ARRAY(Float)
    source_document_id = Column(UUID(as_uuid=True), nullable=False)
