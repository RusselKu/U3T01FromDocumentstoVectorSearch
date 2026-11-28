from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.agent import AgentAskRequest, AgentAskResponse

router = APIRouter()


@router.post(
    "/agent/ask",
    response_model=AgentAskResponse,
    summary="[Rivaldo] Ask the RAG agent (OpenAI-compatible tool-calling loop over /search)",
)
def ask_agent(payload: AgentAskRequest, db: Session = Depends(get_db)):
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail=(
            "TODO (Rivaldo): Implement OpenAI-compatible tool-calling loop calling vector search, "
            "enforcing max_tool_calls and source citations (document + chunk)."
        ),
    )
