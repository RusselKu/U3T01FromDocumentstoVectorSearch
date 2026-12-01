import json
from types import SimpleNamespace
from typing import Any, Dict, List

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import agent as agent_api
from app.db.session import get_db
from app.schemas.agent import AgentAskResponse, AgentCitation, AgentToolCallTrace
from app.schemas.search import SearchResultItem
from app.services.agent import (
    SEARCH_TOOL_NAME,
    AgentConfigurationError,
    RAGAgentService,
)
from app.services.embedder import EmbeddingModelKey


def _make_tool_call(call_id: str, name: str, arguments: Dict[str, Any]):
    return SimpleNamespace(
        id=call_id,
        type="function",
        function=SimpleNamespace(name=name, arguments=json.dumps(arguments)),
    )


def _make_completion(content: str = "", tool_calls: List[Any] | None = None):
    msg = SimpleNamespace(content=content, tool_calls=tool_calls or [])
    return SimpleNamespace(choices=[SimpleNamespace(message=msg)])


class FakeOpenAIClient:
    """Deterministic OpenAI client stub that replays scripted completions."""

    def __init__(self, responses: List[Any]) -> None:
        self._responses = list(responses)
        self.calls: List[Dict[str, Any]] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        if not self._responses:
            raise AssertionError("FakeOpenAIClient ran out of scripted responses")
        return self._responses.pop(0)


def _sample_chunk(
    chunk_id: int,
    document_id: str,
    filename: str,
    chunk_index: int,
    content: str,
    score: float = 0.88,
) -> SearchResultItem:
    return SearchResultItem(
        chunk_id=chunk_id,
        document_id=document_id,
        filename=filename,
        chunk_index=chunk_index,
        content=content,
        similarity_score=score,
    )


def test_agent_answers_without_calling_tool():
    client = FakeOpenAIClient(
        [_make_completion(content="¡Hola! Puedo ayudarte a buscar información en tus documentos.")]
    )
    search_invocations: List[tuple[str, int]] = []

    def fake_search(query: str, top_k: int) -> List[SearchResultItem]:
        search_invocations.append((query, top_k))
        return []

    service = RAGAgentService(
        client=client,
        llm_model="test-llm",
        temperature=0.2,
        max_tool_calls=4,
        default_top_k=5,
    )

    result = service.ask(
        question="Hola, ¿qué puedes hacer?",
        search_model=EmbeddingModelKey.E5,
        search_fn=fake_search,
    )

    assert "ayudarte" in result.answer
    assert result.llm_model == "test-llm"
    assert result.search_model == EmbeddingModelKey.E5
    assert result.tool_calls == []
    assert result.citations == []
    assert search_invocations == []
    assert len(client.calls) == 1
    assert client.calls[0]["tool_choice"] == "auto"


def test_agent_single_tool_call_and_citations():
    chunks = [
        _sample_chunk(
            chunk_id=10,
            document_id="doc-1",
            filename="U3T01.pdf",
            chunk_index=2,
            content="A deactivated document must not appear in search results.",
            score=0.9123,
        )
    ]
    client = FakeOpenAIClient(
        [
            _make_completion(
                tool_calls=[
                    _make_tool_call(
                        "call_1",
                        SEARCH_TOOL_NAME,
                        {"query": "deactivated document search semantics", "top_k": 3},
                    )
                ]
            ),
            _make_completion(
                content=(
                    "Un documento desactivado no aparece en los resultados de búsqueda "
                    "[U3T01.pdf, chunk #2]."
                )
            ),
        ]
    )

    service = RAGAgentService(
        client=client,
        llm_model="llama-3.3-70b-versatile",
        temperature=0.2,
        max_tool_calls=4,
        default_top_k=5,
    )

    result = service.ask(
        question="¿Qué pasa con un documento desactivado?",
        search_model=EmbeddingModelKey.E5,
        search_fn=lambda q, k: chunks,
    )

    assert len(result.tool_calls) == 1
    assert result.tool_calls[0] == AgentToolCallTrace(
        step=1,
        tool_name=SEARCH_TOOL_NAME,
        query="deactivated document search semantics",
        top_k=3,
        results_count=1,
    )
    assert result.citations == [
        AgentCitation(document_id="doc-1", filename="U3T01.pdf", chunk_index=2)
    ]
    assert len(client.calls) == 2


def test_agent_multi_step_tool_calling_and_deduplicated_citations():
    first_chunks = [
        _sample_chunk(1, "doc-a", "architecture.pdf", 0, "pgvector stores 768-dim vectors."),
    ]
    second_chunks = [
        _sample_chunk(2, "doc-b", "benchmark.pdf", 4, "E5 requires query: and passage: prefixes."),
        _sample_chunk(1, "doc-a", "architecture.pdf", 0, "pgvector stores 768-dim vectors."),
    ]
    batches = [first_chunks, second_chunks]

    client = FakeOpenAIClient(
        [
            _make_completion(
                tool_calls=[
                    _make_tool_call("call_1", SEARCH_TOOL_NAME, {"query": "pgvector dimensions"})
                ]
            ),
            _make_completion(
                tool_calls=[
                    _make_tool_call("call_2", SEARCH_TOOL_NAME, {"query": "E5 prefixes", "top_k": 4})
                ]
            ),
            _make_completion(
                content=(
                    "El almacén usa pgvector con vectores de 768 dimensiones "
                    "[architecture.pdf, chunk #0]. Además, E5 usa prefijos query: y passage: "
                    "[benchmark.pdf, chunk #4]. Esto se confirma nuevamente en "
                    "[architecture.pdf, chunk #0]."
                )
            ),
        ]
    )

    service = RAGAgentService(
        client=client,
        llm_model="llama-3.3-70b-versatile",
        temperature=0.2,
        max_tool_calls=4,
        default_top_k=5,
    )

    result = service.ask(
        question="Resume dimensiones de pgvector y prefijos de E5",
        search_model=EmbeddingModelKey.E5,
        search_fn=lambda q, k: batches.pop(0),
    )

    assert [tc.step for tc in result.tool_calls] == [1, 2]
    assert result.tool_calls[0].top_k == 5  # defaulted when omitted by LLM
    assert result.tool_calls[1].top_k == 4
    assert result.citations == [
        AgentCitation(document_id="doc-a", filename="architecture.pdf", chunk_index=0),
        AgentCitation(document_id="doc-b", filename="benchmark.pdf", chunk_index=4),
    ]


def test_agent_respects_max_tool_calls_budget():
    search_count = 0

    def fake_search(query: str, top_k: int) -> List[SearchResultItem]:
        nonlocal search_count
        search_count += 1
        return [
            _sample_chunk(
                chunk_id=search_count,
                document_id="doc-1",
                filename="U3T01.pdf",
                chunk_index=search_count,
                content=f"Evidence chunk {search_count}.",
            )
        ]

    # LLM tries to keep calling tools, then answers once tools are disabled (tool_choice="none")
    client = FakeOpenAIClient(
        [
            _make_completion(
                tool_calls=[_make_tool_call("call_1", SEARCH_TOOL_NAME, {"query": "q1"})]
            ),
            _make_completion(
                tool_calls=[_make_tool_call("call_2", SEARCH_TOOL_NAME, {"query": "q2"})]
            ),
            _make_completion(
                content="Respuesta final con límite alcanzado [U3T01.pdf, chunk #1] y [U3T01.pdf, chunk #2]."
            ),
        ]
    )

    service = RAGAgentService(
        client=client,
        llm_model="test-llm",
        temperature=0.2,
        max_tool_calls=2,
        default_top_k=5,
    )

    result = service.ask(
        question="Pregunta compleja",
        search_model=EmbeddingModelKey.E5,
        search_fn=fake_search,
    )

    assert search_count == 2
    assert len(result.tool_calls) == 2
    assert client.calls[0]["tool_choice"] == "auto"
    assert client.calls[1]["tool_choice"] == "auto"
    assert client.calls[2]["tool_choice"] == "none"
    assert len(result.citations) == 2


def test_agent_respects_max_tool_calls_with_parallel_batch():
    search_queries: List[str] = []

    def fake_search(query: str, top_k: int) -> List[SearchResultItem]:
        search_queries.append(query)
        return [_sample_chunk(1, "doc-1", "U3T01.pdf", 0, "Chunking uses 200 words.")]

    client = FakeOpenAIClient(
        [
            _make_completion(
                tool_calls=[
                    _make_tool_call("call_1", SEARCH_TOOL_NAME, {"query": "q1"}),
                    _make_tool_call("call_2", SEARCH_TOOL_NAME, {"query": "q2"}),
                    _make_tool_call("call_3", SEARCH_TOOL_NAME, {"query": "q3"}),
                ]
            ),
            _make_completion(content="El chunking usa 200 palabras [U3T01.pdf, chunk #0]."),
        ]
    )

    service = RAGAgentService(client=client, llm_model="test-llm", max_tool_calls=2)
    result = service.ask(
        question="¿Cómo funciona el chunking?",
        search_model=EmbeddingModelKey.E5,
        search_fn=fake_search,
    )

    assert search_queries == ["q1", "q2"]
    assert len(result.tool_calls) == 2
    # Every tool_call_id from the assistant batch must get a corresponding tool message
    second_call_messages = client.calls[1]["messages"]
    tool_msg_ids = [m["tool_call_id"] for m in second_call_messages if m["role"] == "tool"]
    assert tool_msg_ids == ["call_1", "call_2", "call_3"]


def test_agent_ignores_hallucinated_citations():
    chunks = [_sample_chunk(1, "doc-1", "U3T01.pdf", 1, "Real content.")]
    client = FakeOpenAIClient(
        [
            _make_completion(
                tool_calls=[_make_tool_call("call_1", SEARCH_TOOL_NAME, {"query": "real"})]
            ),
            _make_completion(
                content="Dato real [U3T01.pdf, chunk #1] y dato inventado [fake.pdf, chunk #99]."
            ),
        ]
    )

    service = RAGAgentService(client=client, llm_model="test-llm", max_tool_calls=4)
    result = service.ask(
        question="Verifica citas",
        search_model=EmbeddingModelKey.SYMMETRIC,
        search_fn=lambda q, k: chunks,
    )

    assert result.citations == [
        AgentCitation(document_id="doc-1", filename="U3T01.pdf", chunk_index=1)
    ]


def test_agent_clamps_top_k_to_configured_default():
    captured_top_k: List[int] = []

    def fake_search(query: str, top_k: int) -> List[SearchResultItem]:
        captured_top_k.append(top_k)
        return [_sample_chunk(1, "doc-1", "U3T01.pdf", 0, "Chunk content.")]

    client = FakeOpenAIClient(
        [
            _make_completion(
                tool_calls=[
                    _make_tool_call("call_1", SEARCH_TOOL_NAME, {"query": "test", "top_k": 50})
                ]
            ),
            _make_completion(content="Resultado [U3T01.pdf, chunk #0]."),
        ]
    )

    service = RAGAgentService(client=client, llm_model="test-llm", default_top_k=5)
    result = service.ask(
        question="Prueba top_k",
        search_model=EmbeddingModelKey.E5,
        search_fn=fake_search,
    )

    assert captured_top_k == [5]
    assert result.tool_calls[0].top_k == 5


def test_agent_matches_basename_and_fullwidth_bracket_citations():
    chunks = [
        _sample_chunk(1, "doc-tasks", "docs/TEAM_TASKS.md", 0, "Bianca owns documents.py."),
        _sample_chunk(2, "doc-agents", "AGENTS.md", 1, "Keep sentence-transformers==6.1.0."),
    ]
    client = FakeOpenAIClient(
        [
            _make_completion(
                tool_calls=[_make_tool_call("call_1", SEARCH_TOOL_NAME, {"query": "owners"})]
            ),
            _make_completion(
                content=(
                    "Bianca implementa los endpoints [TEAM_TASKS.md, chunk #0] y se mantiene "
                    "la versión pineada 【AGENTS.md, chunk #1】."
                )
            ),
        ]
    )

    service = RAGAgentService(client=client, llm_model="test-llm")
    result = service.ask(
        question="¿Quién implementa los endpoints?",
        search_model=EmbeddingModelKey.E5,
        search_fn=lambda q, k: chunks,
    )

    assert result.citations == [
        AgentCitation(document_id="doc-tasks", filename="docs/TEAM_TASKS.md", chunk_index=0),
        AgentCitation(document_id="doc-agents", filename="AGENTS.md", chunk_index=1),
    ]


def test_agent_endpoint_returns_503_when_api_key_missing(monkeypatch):
    app = FastAPI()
    app.include_router(agent_api.router, prefix="/api/v1")
    app.dependency_overrides[get_db] = lambda: None

    def _raise_config_error(*args, **kwargs):
        raise AgentConfigurationError("LLM_API_KEY is not configured.")

    monkeypatch.setattr(agent_api, "ask_rag_agent", _raise_config_error)

    client = TestClient(app)
    resp = client.post("/api/v1/agent/ask", json={"question": "¿Qué es U3T01?"})
    assert resp.status_code == 503
    assert "LLM_API_KEY" in resp.json()["detail"]


def test_agent_endpoint_returns_200_with_valid_schema(monkeypatch):
    app = FastAPI()
    app.include_router(agent_api.router, prefix="/api/v1")
    app.dependency_overrides[get_db] = lambda: None

    expected = AgentAskResponse(
        question="¿Qué modelos usa el pipeline?",
        answer="Usa 3 modelos [U3T01.pdf, chunk #3].",
        llm_model="llama-3.3-70b-versatile",
        search_model=EmbeddingModelKey.E5,
        citations=[AgentCitation(document_id="doc-1", filename="U3T01.pdf", chunk_index=3)],
        tool_calls=[
            AgentToolCallTrace(
                step=1,
                tool_name=SEARCH_TOOL_NAME,
                query="tres modelos de embeddings",
                top_k=5,
                results_count=3,
            )
        ],
    )
    monkeypatch.setattr(agent_api, "ask_rag_agent", lambda **kwargs: expected)

    client = TestClient(app)
    resp = client.post(
        "/api/v1/agent/ask",
        json={"question": "¿Qué modelos usa el pipeline?", "model": "e5"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["answer"] == expected.answer
    assert body["citations"][0]["filename"] == "U3T01.pdf"
    assert body["citations"][0]["chunk_index"] == 3
    assert len(body["tool_calls"]) == 1
