import enum
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Enum as SQLEnum,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


class JobStatus(str, enum.Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class DocumentJob(Base):
    """
    Document registry tracking ingestion lifecycle and active/inactive search state.
    - Deactivating sets `is_active = False` without deleting chunks or embeddings.
    - Reactivating sets `is_active = True` without reprocessing.
    - Deleting cascades to `document_chunks` and all associated embeddings.
    """

    __tablename__ = "document_jobs"

    id = Column(String(36), primary_key=True, index=True)
    filename = Column(String(255), nullable=False)
    file_format = Column(String(20), nullable=False)
    file_size_bytes = Column(BigInteger, nullable=False)
    storage_path = Column(String(512), nullable=False)

    status = Column(SQLEnum(JobStatus), default=JobStatus.PENDING, nullable=False, index=True)
    is_active = Column(Boolean, default=True, nullable=False, index=True)
    progress_percent = Column(Integer, default=0, nullable=False)
    status_message = Column(String(255), default="Encolado para procesamiento", nullable=False)
    chunk_count = Column(Integer, default=0, nullable=False)

    extracted_text = Column(Text, nullable=True)
    extracted_metadata = Column(JSON, nullable=True)
    error_message = Column(Text, nullable=True)

    retry_count = Column(Integer, default=0, nullable=False)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    processing_duration_sec = Column(Float, nullable=True)

    chunks = relationship(
        "DocumentChunk",
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    @property
    def job_id(self) -> str:
        return self.id


class DocumentChunk(Base):
    """
    Chunk-level vector store with typed pgvector columns per embedding model.

    Design justification (Part 2):
    - `emb_u2t02`: vector(768) -> RusselKuAguilar/simcse-bert-uncased-unsup (768 * 4 bytes = 3,072 bytes)
    - `emb_symmetric`: vector(384) -> sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 (384 * 4 bytes = 1,536 bytes)
    - `emb_e5`: vector(768) -> intfloat/multilingual-e5-base (768 * 4 bytes = 3,072 bytes, indexed with "passage: ")

    Fixed-dimension columns enforce dimensional integrity at the DB level,
    enable model-specific pgvector indexes (HNSW/IVFFlat), and keep atomic
    ON DELETE CASCADE from `document_jobs`.
    """

    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_document_chunk_index"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    document_id = Column(
        String(36),
        ForeignKey("document_jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    chunk_index = Column(Integer, nullable=False)
    content = Column(Text, nullable=False)
    word_count = Column(Integer, nullable=False)
    char_start = Column(Integer, nullable=True)
    char_end = Column(Integer, nullable=True)

    # Multi-model fixed-dimension pgvector columns
    emb_u2t02 = Column(Vector(768), nullable=True)
    emb_symmetric = Column(Vector(384), nullable=True)
    emb_e5 = Column(Vector(768), nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    document = relationship("DocumentJob", back_populates="chunks")
