from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.models import DocumentChunk, DocumentJob, JobStatus
from app.db.session import get_db
from app.schemas.search import ModelInfoItem, SearchRequest, SearchResponse, SearchResultItem
from app.services.embedder import MODEL_SPECS, EmbeddingModelKey, embedding_service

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


def execute_vector_search(
    db: Session,
    query: str,
    model: EmbeddingModelKey,
    top_k: int,
) -> List[SearchResultItem]:
    """
    Exact cosine search over chunks of ACTIVE + COMPLETED documents only.

    Shared helper: `POST /api/v1/search` and the RAG agent
    (`app.services.agent.execute_corpus_search`) both call this function, so the
    active-only semantics live in exactly one place.
    """
    model = EmbeddingModelKey(model)
    spec = MODEL_SPECS[model]
    query_vec = embedding_service.embed_query(query, model)

    vector_col = getattr(DocumentChunk, spec.column_name)
    distance = vector_col.cosine_distance(query_vec).label("distance")

    rows = (
        db.query(DocumentChunk, DocumentJob.filename, distance)
        .join(DocumentJob, DocumentChunk.document_id == DocumentJob.id)
        .filter(
            DocumentJob.is_active.is_(True),
            DocumentJob.status == JobStatus.COMPLETED,
            vector_col.is_not(None),
        )
        .order_by(distance.asc(), DocumentChunk.id.asc())
        .limit(top_k)
        .all()
    )

    return [
        SearchResultItem(
            chunk_id=chunk.id,
            document_id=chunk.document_id,
            filename=filename,
            chunk_index=chunk.chunk_index,
            content=chunk.content,
            similarity_score=round(1.0 - float(dist), 4),
        )
        for chunk, filename, dist in rows
    ]


@router.post(
    "/search",
    response_model=SearchResponse,
    summary="[Bianca] Semantic vector search over active documents using selected model",
)
def search_documents(payload: SearchRequest, db: Session = Depends(get_db)):
    query = payload.query.strip()
    if not query:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="La consulta no puede estar vacía.",
        )

    try:
        results = execute_vector_search(db, query, payload.model, payload.top_k)
    except OSError as exc:
        # Model download / Hub access failure inside the container.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"No se pudo cargar el modelo '{payload.model.value}': {exc}",
        ) from exc

    return SearchResponse(
        query=query,
        model=payload.model,
        model_repo_id=MODEL_SPECS[payload.model].repo_id,
        total_results=len(results),
        results=results,
    )
