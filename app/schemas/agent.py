from typing import List, Optional

from pydantic import BaseModel, Field

from app.services.embedder import EmbeddingModelKey


class AgentAskRequest(BaseModel):
    question: str = Field(..., min_length=1, description="Natural-language user question.")
    model: Optional[EmbeddingModelKey] = Field(
        default=None,
        description="Optional override for the vector search model used by the search tool.",
    )


class AgentCitation(BaseModel):
    document_id: str
    filename: str
    chunk_index: int


class AgentToolCallTrace(BaseModel):
    step: int
    tool_name: str
    query: str
    top_k: int
    results_count: int


class AgentAskResponse(BaseModel):
    question: str
    answer: str
    llm_model: str
    search_model: EmbeddingModelKey
    citations: List[AgentCitation]
    tool_calls: List[AgentToolCallTrace]
