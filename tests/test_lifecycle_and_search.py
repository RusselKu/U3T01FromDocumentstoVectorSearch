"""
Lifecycle + vector search semantics (Parts 2 & 3) against a real PostgreSQL + pgvector.

- Every test runs inside an outer transaction that is rolled back at the end
  (endpoint `commit()` calls only release SAVEPOINTs), so the team's data in the
  docker database is never modified.
- Embeddings are deterministic fake vectors: no model downloads, no GPU.
- If PostgreSQL/pgvector is not reachable (e.g. lightweight CI runner) the module
  is skipped. Run it inside the stack:
      docker compose exec -T api pytest -v tests/test_lifecycle_and_search.py
  or point TEST_DATABASE_URL to any PostgreSQL with the `vector` extension.
"""

import os
import uuid
from typing import Dict, List

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.api.v1 import documents as documents_api
from app.api.v1 import search as search_api
from app.config import settings
from app.db.models import Base, DocumentChunk, DocumentJob, JobStatus
from app.db.session import get_db
from app.services.embedder import EmbeddingModelKey

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", settings.DATABASE_URL)

DIMS = {"emb_u2t02": 768, "emb_symmetric": 384, "emb_e5": 768}


def _axis_vector(dim: int, axis: int, weight: float = 1.0) -> List[float]:
    """Unit-ish vector pointing mostly along `axis` (cosine similarity is easy to reason about)."""
    vec = [0.0] * dim
    vec[axis] = weight
    vec[(axis + 1) % dim] = (1.0 - weight**2) ** 0.5 if weight < 1.0 else 0.0
    return vec


@pytest.fixture(scope="module")
def engine():
    try:
        eng = create_engine(TEST_DATABASE_URL, pool_pre_ping=True)
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
            available = conn.execute(
                text("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'")
            ).scalar()
    except Exception as exc:  # pragma: no cover - depends on environment
        pytest.skip(f"PostgreSQL no disponible para tests de integración: {exc}")
    if not available:  # pragma: no cover
        pytest.skip("La extensión pgvector no está disponible en este PostgreSQL.")
    yield eng
    eng.dispose()


@pytest.fixture()
def db_session(engine):
    connection = engine.connect()
    outer = connection.begin()
    connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=connection)
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    # Isolate tests from any pre-existing documents in the DB (rolled back by outer.rollback()).
    session.query(DocumentJob).delete()
    session.flush()
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        connection.close()


@pytest.fixture()
def storage_dir(tmp_path, monkeypatch):
    (tmp_path / "uploads").mkdir()
    (tmp_path / "extracted").mkdir()
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture()
def fake_query_embeddings(monkeypatch):
    """Map query text -> vector axis so tests control which chunk is nearest."""
    axes: Dict[str, int] = {}

    def fake_embed_query(query, model_key, e5_mode=None):
        column = search_api.MODEL_SPECS[EmbeddingModelKey(model_key)].column_name
        return _axis_vector(DIMS[column], axes.get(query, 0))

    monkeypatch.setattr(search_api.embedding_service, "embed_query", fake_embed_query)
    return axes


@pytest.fixture()
def client(db_session, storage_dir, fake_query_embeddings):
    app = FastAPI()
    app.include_router(documents_api.router, prefix="/api/v1")
    app.include_router(search_api.router, prefix="/api/v1")

    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client


def _make_document(
    db: Session,
    storage_dir,
    filename: str,
    chunk_axes: List[int],
    status: JobStatus = JobStatus.COMPLETED,
    is_active: bool = True,
) -> DocumentJob:
    job_id = str(uuid.uuid4())
    upload_path = storage_dir / "uploads" / f"{job_id}.txt"
    upload_path.write_text(f"contenido de {filename}", encoding="utf-8")
    (storage_dir / "extracted" / f"{job_id}.txt").write_text("texto extraído", encoding="utf-8")

    job = DocumentJob(
        id=job_id,
        filename=filename,
        file_format="txt",
        file_size_bytes=upload_path.stat().st_size,
        storage_path=str(upload_path),
        status=status,
        is_active=is_active,
        chunk_count=len(chunk_axes),
        progress_percent=100 if status == JobStatus.COMPLETED else 10,
        status_message="test",
    )
    db.add(job)
    db.flush()
    for idx, axis in enumerate(chunk_axes):
        db.add(
            DocumentChunk(
                document_id=job_id,
                chunk_index=idx,
                content=f"{filename} chunk {idx}",
                word_count=3,
                emb_u2t02=_axis_vector(768, axis),
                emb_symmetric=_axis_vector(384, axis),
                emb_e5=_axis_vector(768, axis),
            )
        )
    db.commit()
    return job


def _search(client: TestClient, query: str, model: str = "e5", top_k: int = 10) -> dict:
    response = client.post(
        "/api/v1/search", json={"query": query, "model": model, "top_k": top_k}
    )
    assert response.status_code == 200, response.text
    return response.json()


def _chunk_vectors(db: Session, job_id: str):
    return [
        (c.id, list(c.emb_e5), list(c.emb_symmetric), list(c.emb_u2t02))
        for c in db.query(DocumentChunk)
        .filter(DocumentChunk.document_id == job_id)
        .order_by(DocumentChunk.chunk_index)
        .all()
    ]


# ---------------------------------------------------------------------------
# Vector search
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("model", ["u2t02", "symmetric", "e5"])
def test_search_ranks_by_cosine_similarity_for_each_model(
    client, db_session, storage_dir, fake_query_embeddings, model
):
    doc = _make_document(db_session, storage_dir, "manual.pdf", chunk_axes=[5, 1, 2])
    fake_query_embeddings["¿qué dice el capítulo uno?"] = 1

    body = _search(client, "¿qué dice el capítulo uno?", model=model, top_k=2)

    assert body["model"] == model
    assert body["total_results"] == 2
    top = body["results"][0]
    assert top["document_id"] == doc.id
    assert top["filename"] == "manual.pdf"
    assert top["chunk_index"] == 1
    assert top["similarity_score"] == pytest.approx(1.0, abs=1e-4)
    assert body["results"][1]["similarity_score"] < top["similarity_score"]


def test_search_only_returns_completed_documents(client, db_session, storage_dir):
    done = _make_document(db_session, storage_dir, "listo.pdf", [0])
    _make_document(db_session, storage_dir, "procesando.pdf", [0], status=JobStatus.PROCESSING)
    _make_document(db_session, storage_dir, "fallido.pdf", [0], status=JobStatus.FAILED)

    ids = {r["document_id"] for r in _search(client, "q")["results"]}
    assert ids == {done.id}


def test_search_respects_top_k(client, db_session, storage_dir):
    _make_document(db_session, storage_dir, "largo.pdf", list(range(8)))
    assert _search(client, "q", top_k=3)["total_results"] == 3


def test_execute_vector_search_is_shared_with_agent(db_session, storage_dir, fake_query_embeddings):
    doc = _make_document(db_session, storage_dir, "compartido.pdf", [3])
    fake_query_embeddings["agente"] = 3

    results = search_api.execute_vector_search(
        db=db_session, query="agente", model=EmbeddingModelKey.E5, top_k=1
    )
    assert [(r.document_id, r.chunk_index) for r in results] == [(doc.id, 0)]


# ---------------------------------------------------------------------------
# Lifecycle semantics
# ---------------------------------------------------------------------------


def test_deactivated_document_is_excluded_but_vectors_are_kept(client, db_session, storage_dir):
    keep = _make_document(db_session, storage_dir, "activo.pdf", [0])
    hide = _make_document(db_session, storage_dir, "oculto.pdf", [0, 1])
    vectors_before = _chunk_vectors(db_session, hide.id)

    response = client.patch(f"/api/v1/documents/{hide.id}/deactivate")
    assert response.status_code == 200
    assert response.json()["is_active"] is False

    for model in ("u2t02", "symmetric", "e5"):
        ids = {r["document_id"] for r in _search(client, "q", model=model)["results"]}
        assert hide.id not in ids
        assert keep.id in ids

    db_session.expire_all()
    assert _chunk_vectors(db_session, hide.id) == vectors_before


def test_reactivated_document_returns_without_reprocessing(
    client, db_session, storage_dir, monkeypatch
):
    doc = _make_document(db_session, storage_dir, "vuelve.pdf", [0, 1])
    vectors_before = _chunk_vectors(db_session, doc.id)

    enqueued = []
    monkeypatch.setattr(
        documents_api.process_document_job, "delay", lambda *a, **k: enqueued.append(a)
    )

    client.patch(f"/api/v1/documents/{doc.id}/deactivate")
    assert all(r["document_id"] != doc.id for r in _search(client, "q")["results"])

    response = client.patch(f"/api/v1/documents/{doc.id}/activate")
    assert response.status_code == 200
    assert response.json()["is_active"] is True

    assert any(r["document_id"] == doc.id for r in _search(client, "q")["results"])
    assert enqueued == []

    db_session.expire_all()
    job = db_session.get(DocumentJob, doc.id)
    assert job.status == JobStatus.COMPLETED
    assert job.chunk_count == 2
    # Same chunk rows (same ids) and same vectors: nothing was re-embedded.
    assert _chunk_vectors(db_session, doc.id) == vectors_before


def test_delete_removes_job_chunks_embeddings_and_files(client, db_session, storage_dir):
    doc = _make_document(db_session, storage_dir, "borrar.pdf", [0, 1, 2])
    other = _make_document(db_session, storage_dir, "otro.pdf", [0])
    upload_path = doc.storage_path
    extracted_path = storage_dir / "extracted" / f"{doc.id}.txt"
    assert os.path.exists(upload_path) and extracted_path.exists()

    response = client.delete(f"/api/v1/documents/{doc.id}")
    assert response.status_code == 200
    assert response.json()["deleted_chunks"] == 3

    db_session.expire_all()
    assert db_session.get(DocumentJob, doc.id) is None
    remaining = db_session.query(DocumentChunk).filter(DocumentChunk.document_id == doc.id)
    assert remaining.count() == 0
    assert not os.path.exists(upload_path)
    assert not extracted_path.exists()

    ids = {r["document_id"] for r in _search(client, "q")["results"]}
    assert ids == {other.id}
    assert client.get(f"/api/v1/jobs/{doc.id}").status_code == 404


def test_delete_tolerates_missing_files(client, db_session, storage_dir):
    doc = _make_document(db_session, storage_dir, "sin_archivo.pdf", [0])
    os.remove(doc.storage_path)
    os.remove(storage_dir / "extracted" / f"{doc.id}.txt")

    response = client.delete(f"/api/v1/documents/{doc.id}")
    assert response.status_code == 200
    assert response.json()["deleted_chunks"] == 1


def test_lifecycle_is_idempotent(client, db_session, storage_dir):
    doc = _make_document(db_session, storage_dir, "doble.pdf", [0])
    assert client.patch(f"/api/v1/documents/{doc.id}/activate").json()["is_active"] is True
    client.patch(f"/api/v1/documents/{doc.id}/deactivate")
    second = client.patch(f"/api/v1/documents/{doc.id}/deactivate")
    assert second.status_code == 200
    assert second.json()["is_active"] is False


@pytest.mark.parametrize(
    "method,path",
    [
        ("patch", "/api/v1/documents/{id}/deactivate"),
        ("patch", "/api/v1/documents/{id}/activate"),
        ("delete", "/api/v1/documents/{id}"),
    ],
)
def test_lifecycle_unknown_document_returns_404(client, method, path):
    response = getattr(client, method)(path.format(id=str(uuid.uuid4())))
    assert response.status_code == 404
