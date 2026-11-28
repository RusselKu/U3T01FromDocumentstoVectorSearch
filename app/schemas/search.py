from typing import List

from pydantic import BaseModel, Field

from app.services.embedder import EmbeddingModelKey


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1, description="User search query.")
    model: EmbeddingModelKey = Field(
        default=EmbeddingModelKey.E5,
        description="Embedding model used to answer the query (u2t02, symmetric, e5).",
    )
    top_k: int = Field(default=5, ge=1, le=50, description="Number of top chunks to return.")


class SearchResultItem(BaseModel):
    chunk_id: int
    document_id: str
    filename: str
    chunk_index: int
    content: str
    similarity_score: float


class SearchResponse(BaseModel):
    query: str
    model: EmbeddingModelKey
    model_repo_id: str
    total_results: int
    results: List[SearchResultItem]


class ModelInfoItem(BaseModel):
    key: EmbeddingModelKey
    repo_id: str
    dimension: int
    column_name: str
    is_asymmetric: bool
    description: str
