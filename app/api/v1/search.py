from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.search import ModelInfoItem, SearchRequest, SearchResponse
from app.services.embedder import MODEL_SPECS

router = APIRouter()


@router.get(
    "/models",
    response_model=List[ModelInfoItem],
    summary="List the 3 configured embedding models and their dimensions",
)
def list_models():
    return [
        ModelInfoItem(
            key=spec.key,
            repo_id=spec.repo_id,
            dimension=spec.dimension,
            column_name=spec.column_name,
            is_asymmetric=spec.is_asymmetric,
            description=spec.description,
        )
        for spec in MODEL_SPECS.values()
    ]


@router.post(
    "/search",
    response_model=SearchResponse,
    summary="[Bianca] Semantic vector search over active documents using selected model",
)
def search_documents(payload: SearchRequest, db: Session = Depends(get_db)):
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail=(
            "TODO (Bianca): Embed query with embedding_service.embed_query(), "
            "query DocumentChunk joined with DocumentJob (is_active == True, status == COMPLETED) "
            "ordered by cosine_distance, and return top_k SearchResultItem."
        ),
    )
