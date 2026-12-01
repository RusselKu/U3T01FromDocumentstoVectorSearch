import json
import logging
import os
import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from openai import OpenAI, OpenAIError
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import DocumentChunk, DocumentJob, JobStatus
from app.schemas.agent import AgentAskResponse, AgentCitation, AgentToolCallTrace
from app.schemas.search import SearchResponse, SearchResultItem
from app.services.embedder import MODEL_SPECS, EmbeddingModelKey, embedding_service

logger = logging.getLogger(__name__)

SEARCH_TOOL_NAME = "search_corpus"

AGENT_SYSTEM_PROMPT = (
    "You are a precise, evidence-grounded RAG assistant for a document vector search system. "
    "You have access to a tool called `search_corpus` that searches the active document collection "
    "by semantic similarity.\n\n"
    "Rules:\n"
    "1. Decide whether you need to search the corpus before answering. For questions about the "
    "documents, facts, specifications, requirements, or details in the collection, call "
    "`search_corpus` with a focused query. You may refine and call the tool again if the first "
    "search does not retrieve enough evidence.\n"
    "2. For simple greetings or meta-questions that do not require document facts, you may answer "
    "directly without calling any tool.\n"
    "3. Ground every factual claim from the corpus strictly in the retrieved chunks. Never invent "
    "facts, numbers, filenames, or chunk indices.\n"
    "4. Citation requirement: Every claim based on the corpus MUST explicitly cite its source "
    "document and chunk index using the exact format `[filename, chunk #<index>]` "
    "(for example: `[U3T01.pdf, chunk #2]`).\n"
    "5. If the retrieved chunks do not contain enough evidence to answer the question, state "
    "clearly that the active corpus does not contain sufficient information to answer it.\n"
    "6. Reply in the same language as the user's question."
)

def build_search_tool_schema(max_top_k: int) -> Dict[str, Any]:
    """Build the OpenAI function-calling schema for `search_corpus`."""
    return {
        "type": "function",
        "function": {
            "name": SEARCH_TOOL_NAME,
            "description": (
                "Search the active document corpus using semantic vector search and return the "
                "most relevant text chunks with filename, chunk index, and similarity score."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": (
                            "Focused natural-language search query to retrieve relevant chunks."
                        ),
                    },
                    "top_k": {
                        "type": "integer",
                        "description": (
                            f"Number of top matching chunks to retrieve (1 to {max_top_k}, "
                            f"default {max_top_k})."
                        ),
                        "minimum": 1,
                        "maximum": max_top_k,
                    },
                },
                "required": ["query"],
            },
        },
    }


SEARCH_CORPUS_TOOL_SCHEMA: Dict[str, Any] = build_search_tool_schema(settings.AGENT_TOP_K)

SearchFn = Callable[[str, int], List[SearchResultItem]]


class AgentConfigurationError(RuntimeError):
    """Raised when the LLM API configuration is missing or invalid."""


class AgentUpstreamError(RuntimeError):
    """Raised when the upstream OpenAI-compatible LLM provider returns an error."""


def resolve_search_model(model_override: Optional[EmbeddingModelKey] = None) -> EmbeddingModelKey:
    """Resolve the search model override or fall back to settings.AGENT_DEFAULT_SEARCH_MODEL."""
    if model_override is not None:
        return model_override
    try:
        return EmbeddingModelKey(settings.AGENT_DEFAULT_SEARCH_MODEL)
    except ValueError:
        return EmbeddingModelKey.E5


def execute_corpus_search(
    db: Session,
    query: str,
    model: EmbeddingModelKey,
    top_k: int,
) -> List[SearchResultItem]:
    """
    Execute semantic vector search over active COMPLETED documents.

    Reuses `app.api.v1.search.execute_vector_search` when available (Bianca's module),
    and falls back to an equivalent direct pgvector query so this module works
    independently in parallel branches without merge conflicts.
    """
    from app.api.v1 import search as search_api

    shared_fn = getattr(search_api, "execute_vector_search", None)
    if callable(shared_fn):
        result = shared_fn(db=db, query=query, model=model, top_k=top_k)
        if isinstance(result, SearchResponse):
            return list(result.results)
        return list(result)

    spec = MODEL_SPECS[model]
    query_vec = embedding_service.embed_query(query, model)
    vector_col = getattr(DocumentChunk, spec.column_name)
    distance_expr = vector_col.cosine_distance(query_vec).label("distance")

    rows = (
        db.query(DocumentChunk, DocumentJob.filename, distance_expr)
        .join(DocumentJob, DocumentChunk.document_id == DocumentJob.id)
        .filter(
            DocumentJob.is_active.is_(True),
            DocumentJob.status == JobStatus.COMPLETED,
            vector_col.is_not(None),
        )
        .order_by(distance_expr.asc())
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
            similarity_score=round(1.0 - float(distance), 4),
        )
        for chunk, filename, distance in rows
    ]


def format_search_results_for_llm(query: str, results: Sequence[SearchResultItem]) -> str:
    """Format retrieved chunks in a compact, citation-friendly format for the LLM."""
    if not results:
        return f'No matching chunks found in active documents for query "{query}".'

    lines = [f'Retrieved {len(results)} chunk(s) for query "{query}":']
    for item in results:
        lines.append(
            f"[{item.filename} | chunk #{item.chunk_index} | score={item.similarity_score:.4f} | "
            f"{item.content}]"
        )
    return "\n".join(lines)


def _parse_tool_arguments(
    raw_arguments: Optional[str],
    fallback_query: str,
    default_top_k: int,
) -> Tuple[str, int]:
    """Parse JSON arguments returned by the LLM for `search_corpus` safely."""
    parsed: Dict[str, Any] = {}
    if raw_arguments:
        try:
            candidate = json.loads(raw_arguments)
            if isinstance(candidate, dict):
                parsed = candidate
        except (TypeError, ValueError):
            logger.warning("Failed to parse tool call arguments as JSON; using fallbacks.")

    query = str(parsed.get("query") or fallback_query).strip() or fallback_query

    raw_top_k = parsed.get("top_k", default_top_k)
    try:
        top_k = int(raw_top_k)
    except (TypeError, ValueError):
        top_k = default_top_k
    top_k = max(1, min(top_k, default_top_k))
    return query, top_k


def extract_citations(
    answer: str,
    retrieved_chunks: Sequence[SearchResultItem],
) -> List[AgentCitation]:
    """
    Extract verified `AgentCitation` entries referenced in the agent's final answer.

    Matches citations such as `[U3T01.pdf, chunk #2]`, `[U3T01.pdf | chunk 2]`, or
    `U3T01.pdf (chunk #2)` against the chunks actually retrieved during the loop so
    citations are grounded and include the true `document_id`.
    """
    if not answer or not retrieved_chunks:
        return []

    chunk_lookup: Dict[Tuple[str, int], SearchResultItem] = {}
    alias_lookup: Dict[Tuple[str, int], SearchResultItem] = {}
    by_chunk_index: Dict[int, List[SearchResultItem]] = {}
    for item in retrieved_chunks:
        key = (item.filename.lower(), item.chunk_index)
        chunk_lookup.setdefault(key, item)
        alias_lookup.setdefault(key, item)
        basename = os.path.basename(item.filename).lower()
        if basename and basename != item.filename.lower():
            alias_lookup.setdefault((basename, item.chunk_index), item)
        by_chunk_index.setdefault(item.chunk_index, []).append(item)

    citations: List[AgentCitation] = []
    seen: set[Tuple[str, int]] = set()

    def _add(item: SearchResultItem) -> None:
        dedup_key = (item.document_id, item.chunk_index)
        if dedup_key not in seen:
            seen.add(dedup_key)
            citations.append(
                AgentCitation(
                    document_id=item.document_id,
                    filename=item.filename,
                    chunk_index=item.chunk_index,
                )
            )

    # 1. Explicit matches containing filename (or basename) + chunk index(es)
    for (name_lower, chunk_idx), item in alias_lookup.items():
        escaped_name = re.escape(name_lower)
        direct_pattern = rf"{escaped_name}[\s,|\-:(]*chunks?\s*#?\s*{chunk_idx}\b"
        if re.search(direct_pattern, answer, flags=re.IGNORECASE):
            _add(item)

    # 2. Multi-chunk citations inside the same bracket/parenthesis, e.g. `[doc.pdf, chunks #1, #2]`
    for segment in re.findall(r"[\[\(【]([^\]\)】]+)[\]\)】]", answer):
        seg_lower = segment.lower()
        for name_lower in {k[0] for k in alias_lookup}:
            if name_lower in seg_lower and "chunk" in seg_lower:
                after_chunk = seg_lower.split("chunk", 1)[1]
                for num_str in re.findall(r"#?\s*(\d+)\b", after_chunk):
                    item = alias_lookup.get((name_lower, int(num_str)))
                    if item is not None:
                        _add(item)

    # 3. Fallback: standalone chunk references like `[chunk #2]` when chunk_index is unambiguous
    if not citations:
        for match in re.finditer(r"chunks?\s*#?\s*(\d+)\b", answer, flags=re.IGNORECASE):
            idx = int(match.group(1))
            candidates = by_chunk_index.get(idx, [])
            unique_docs = {c.document_id for c in candidates}
            if len(unique_docs) == 1:
                _add(candidates[0])

    return citations


def _serialize_assistant_message(message: Any) -> Dict[str, Any]:
    """Convert an OpenAI SDK ChatCompletionMessage (or mock) into a clean message dict."""
    serialized: Dict[str, Any] = {
        "role": "assistant",
        "content": getattr(message, "content", None) or "",
    }
    tool_calls = getattr(message, "tool_calls", None)
    if tool_calls:
        serialized["tool_calls"] = [
            {
                "id": tc.id,
                "type": getattr(tc, "type", "function"),
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments or "{}",
                },
            }
            for tc in tool_calls
        ]
    return serialized


def _validate_api_key(api_key: str) -> None:
    cleaned = (api_key or "").strip()
    if not cleaned or cleaned.lower() in {"your_api_key_here", "changeme", "sk-placeholder"}:
        raise AgentConfigurationError(
            "LLM_API_KEY is not configured. Set a valid OpenAI-compatible API key in .env."
        )


class RAGAgentService:
    """OpenAI-compatible RAG agent implementing an iterative tool-calling loop."""

    def __init__(
        self,
        client: Optional[OpenAI] = None,
        llm_model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tool_calls: Optional[int] = None,
        default_top_k: Optional[int] = None,
        system_prompt: str = AGENT_SYSTEM_PROMPT,
    ) -> None:
        self._client = client
        self.llm_model = llm_model or settings.LLM_MODEL
        self.temperature = (
            settings.AGENT_TEMPERATURE if temperature is None else float(temperature)
        )
        self.max_tool_calls = (
            settings.AGENT_MAX_TOOL_CALLS if max_tool_calls is None else int(max_tool_calls)
        )
        self.default_top_k = (
            settings.AGENT_TOP_K if default_top_k is None else int(default_top_k)
        )
        self.system_prompt = system_prompt

    def _get_client(self) -> OpenAI:
        if self._client is not None:
            return self._client
        _validate_api_key(settings.LLM_API_KEY)
        self._client = OpenAI(
            api_key=settings.LLM_API_KEY,
            base_url=settings.LLM_BASE_URL,
        )
        return self._client

    def _create_completion(
        self,
        client: OpenAI,
        messages: List[Dict[str, Any]],
        allow_tools: bool,
    ) -> Any:
        kwargs: Dict[str, Any] = {
            "model": self.llm_model,
            "temperature": self.temperature,
            "messages": messages,
            "tools": [build_search_tool_schema(self.default_top_k)],
            "tool_choice": "auto" if allow_tools else "none",
        }
        try:
            return client.chat.completions.create(**kwargs)
        except OpenAIError as exc:
            # Some OpenAI-compatible providers (e.g. Groq) raise 400 `tool_use_failed`
            # when `tool_choice="none"` is passed alongside `tools` and the model still
            # attempts a tool call. Retry once without `tools` to obtain a clean synthesis.
            if not allow_tools and "tool_use_failed" in str(exc):
                logger.warning(
                    "Retrying final synthesis without tools after provider tool_use_failed: %s",
                    exc,
                )
                fallback_messages = [
                    *messages,
                    {
                        "role": "user",
                        "content": (
                            "No further tool calls are allowed. Provide the final answer now "
                            "using only the evidence already retrieved, with [filename, chunk #n] "
                            "citations."
                        ),
                    },
                ]
                try:
                    return client.chat.completions.create(
                        model=self.llm_model,
                        temperature=self.temperature,
                        messages=fallback_messages,
                    )
                except OpenAIError as retry_exc:
                    exc = retry_exc

            logger.error("Upstream LLM API error (%s): %s", type(exc).__name__, exc)
            raise AgentUpstreamError(
                f"Upstream LLM request failed ({type(exc).__name__}). "
                "Verify LLM_BASE_URL, LLM_MODEL, and LLM_API_KEY in .env."
            ) from exc

    def ask(
        self,
        question: str,
        search_model: EmbeddingModelKey,
        search_fn: SearchFn,
    ) -> AgentAskResponse:
        client = self._get_client()

        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": question},
        ]
        tool_traces: List[AgentToolCallTrace] = []
        retrieved_chunks: List[SearchResultItem] = []
        tool_calls_used = 0
        final_answer = ""

        while True:
            allow_tools = tool_calls_used < self.max_tool_calls
            response = self._create_completion(client, messages, allow_tools=allow_tools)
            assistant_msg = response.choices[0].message
            requested_calls = getattr(assistant_msg, "tool_calls", None) or []

            if not requested_calls or not allow_tools:
                final_answer = (getattr(assistant_msg, "content", None) or "").strip()
                break

            messages.append(_serialize_assistant_message(assistant_msg))

            for tc in requested_calls:
                tool_name = tc.function.name
                if tool_calls_used >= self.max_tool_calls:
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "content": (
                                "Maximum tool call budget reached. Provide your final answer now "
                                "using only the evidence already retrieved."
                            ),
                        }
                    )
                    continue

                if tool_name != SEARCH_TOOL_NAME:
                    tool_calls_used += 1
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "content": (
                                f"Unknown tool '{tool_name}'. Available tool: '{SEARCH_TOOL_NAME}'."
                            ),
                        }
                    )
                    continue

                tool_calls_used += 1
                query, top_k = _parse_tool_arguments(
                    raw_arguments=tc.function.arguments,
                    fallback_query=question,
                    default_top_k=self.default_top_k,
                )

                results = list(search_fn(query, top_k))
                retrieved_chunks.extend(results)
                tool_traces.append(
                    AgentToolCallTrace(
                        step=tool_calls_used,
                        tool_name=tool_name,
                        query=query,
                        top_k=top_k,
                        results_count=len(results),
                    )
                )

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": format_search_results_for_llm(query, results),
                    }
                )

        if not final_answer:
            final_answer = (
                "No se pudo generar una respuesta a partir del corpus activo con la información "
                "recuperada."
            )

        citations = extract_citations(final_answer, retrieved_chunks)

        return AgentAskResponse(
            question=question,
            answer=final_answer,
            llm_model=self.llm_model,
            search_model=search_model,
            citations=citations,
            tool_calls=tool_traces,
        )


def ask_rag_agent(
    question: str,
    db: Session,
    model_override: Optional[EmbeddingModelKey] = None,
    service: Optional[RAGAgentService] = None,
) -> AgentAskResponse:
    """High-level entry point called by `POST /api/v1/agent/ask`."""
    search_model = resolve_search_model(model_override)
    agent_service = service or RAGAgentService()

    def _search(query: str, top_k: int) -> List[SearchResultItem]:
        return execute_corpus_search(db=db, query=query, model=search_model, top_k=top_k)

    return agent_service.ask(
        question=question,
        search_model=search_model,
        search_fn=_search,
    )
