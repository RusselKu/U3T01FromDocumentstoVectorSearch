from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.agent import AgentAskRequest, AgentAskResponse
from app.services.agent import (
    AgentConfigurationError,
    AgentUpstreamError,
    ask_rag_agent,
)

router = APIRouter()


@router.post(
    "/agent/ask",
    response_model=AgentAskResponse,
    summary="[Rivaldo] Ask the RAG agent (OpenAI-compatible tool-calling loop over /search)",
)
def ask_agent(payload: AgentAskRequest, db: Session = Depends(get_db)):
    try:
        return ask_rag_agent(
            question=payload.question,
            db=db,
            model_override=payload.model,
        )
    except AgentConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except AgentUpstreamError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
