#!/usr/bin/env python3
"""
Reproducible retrieval benchmark for U3T01.

Docker examples (if scripts/ or benchmark/ are not in the running image):
  docker compose run --rm \
    -v "$PWD/scripts:/app/scripts:ro" \
    -v "$PWD/benchmark:/app/benchmark" \
    api python scripts/run_benchmark.py \
    --queries /app/benchmark/labeled_queries.json

  docker compose run --rm \
    -v "$PWD/scripts:/app/scripts:ro" \
    -v "$PWD/benchmark:/app/benchmark" \
    api python scripts/run_benchmark.py \
    --queries /app/benchmark/preliminary_queries.json \
    --table /app/benchmark/results/benchmark_table.md \
    --csv /app/benchmark/results/benchmark_table.csv

The script is read-only with respect to PostgreSQL: it never inserts, updates,
or deletes records. E5 NO_PREFIX/SWAPPED embeddings are recalculated in memory.
Candidate ranking and metric calculation are NumPy operations in this script;
pgvector cosine-distance queries belong to a later SQL analysis stage.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.db.models import DocumentChunk, DocumentJob, JobStatus  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.services.embedder import (  # noqa: E402
    E5Mode,
    EmbeddingModelKey,
    embedding_service,
)


DEFAULT_QUERIES = Path("benchmark/labeled_queries.json")
DEFAULT_TABLE = Path("benchmark/results/benchmark_table.md")
DEFAULT_CSV = Path("benchmark/results/benchmark_table.csv")


class BenchmarkError(RuntimeError):
    """Clear, user-facing benchmark validation or data error."""


@dataclass(frozen=True)
class Candidate:
    chunk_id: int
    document_id: str
    filename: str
    chunk_index: int
    content: str
    u2t02: np.ndarray | None
    symmetric: np.ndarray | None
    e5: np.ndarray | None


@dataclass(frozen=True)
class LabeledQuery:
    query_id: str
    query: str
    query_type: str
    language: str
    relevant: dict[tuple[str, int], int]


def _vector(value: object, expected_dim: int, label: str) -> np.ndarray | None:
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise BenchmarkError(f"Vector inválido para {label}: {value}") from exc
    try:
        vector = np.asarray(value, dtype=np.float64).reshape(-1)
    except (TypeError, ValueError) as exc:
        raise BenchmarkError(f"Vector inválido para {label}: {exc}") from exc
    if vector.size != expected_dim:
        raise BenchmarkError(
            f"Dimensión inesperada para {label}: {vector.size}, se esperaba {expected_dim}"
        )
    return vector


def load_queries(path: Path) -> list[LabeledQuery]:
    if not path.exists():
        raise BenchmarkError(
            f"No existe el archivo de consultas etiquetadas: {path}\n"
            "Indique otro JSON con --queries o cree el archivo cuando Jona lo entregue."
        )
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise BenchmarkError(f"JSON inválido en {path}: línea {exc.lineno}, columna {exc.colno}: {exc.msg}") from exc

    if not isinstance(raw, list):
        raise BenchmarkError(
            f"El JSON {path} debe contener una lista de objetos; formato esperado: [{{...}}]"
        )
    if not raw:
        raise BenchmarkError(f"El archivo {path} no contiene consultas.")

    queries: list[LabeledQuery] = []
    seen_ids: set[str] = set()
    relevant_count = 0

    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise BenchmarkError(f"Consulta #{index} debe ser un objeto JSON.")
        query_id = str(item.get("query_id", "")).strip()
        query_text = str(item.get("query", "")).strip()
        if not query_id:
            raise BenchmarkError(f"Consulta #{index} no tiene query_id válido.")
        if query_id in seen_ids:
            raise BenchmarkError(f"query_id duplicado: {query_id}")
        seen_ids.add(query_id)
        if not query_text:
            raise BenchmarkError(f"La consulta {query_id} tiene texto vacío.")

        relevant_items = item.get("relevant_chunks")
        if not isinstance(relevant_items, list):
            raise BenchmarkError(
                f"La consulta {query_id} debe tener relevant_chunks como lista."
            )

        relevant: dict[tuple[str, int], int] = {}
        for relevant_index, rel in enumerate(relevant_items, start=1):
            if not isinstance(rel, dict):
                raise BenchmarkError(
                    f"Relevancia #{relevant_index} de {query_id} debe ser un objeto JSON."
                )
            filename = str(rel.get("filename", "")).strip()
            chunk_index = rel.get("chunk_index")
            grade = rel.get("grade")
            if not filename:
                raise BenchmarkError(f"Relevancia #{relevant_index} de {query_id} no tiene filename.")
            if not isinstance(chunk_index, int) or isinstance(chunk_index, bool):
                raise BenchmarkError(
                    f"Relevancia #{relevant_index} de {query_id} tiene chunk_index inválido."
                )
            if isinstance(grade, bool) or not isinstance(grade, (int, float)):
                raise BenchmarkError(
                    f"Relevancia #{relevant_index} de {query_id} tiene grade inválido."
                )
            grade_int = int(grade)
            if grade_int != grade:
                raise BenchmarkError(
                    f"Relevancia #{relevant_index} de {query_id} debe tener grade entero."
                )
            if grade_int < 0:
                raise BenchmarkError(
                    f"Relevancia #{relevant_index} de {query_id} tiene grade negativo."
                )
            key = (filename, chunk_index)
            relevant[key] = max(relevant.get(key, 0), grade_int)
            if grade_int > 0:
                relevant_count += 1

        queries.append(
            LabeledQuery(
                query_id=query_id,
                query=query_text,
                query_type=str(item.get("type") or "unknown").strip() or "unknown",
                language=str(item.get("language") or "unknown").strip() or "unknown",
                relevant=relevant,
            )
        )

    if relevant_count == 0:
        raise BenchmarkError(
            f"El archivo {path} no contiene ninguna relevancia con grade > 0."
        )
    return queries


def load_candidates() -> list[Candidate]:
    db = SessionLocal()
    try:
        rows = (
            db.query(DocumentChunk, DocumentJob.filename)
            .join(DocumentJob, DocumentChunk.document_id == DocumentJob.id)
            .filter(
                DocumentJob.is_active.is_(True),
                DocumentJob.status == JobStatus.COMPLETED,
            )
            .order_by(DocumentChunk.id.asc())
            .all()
        )
    except Exception as exc:
        raise BenchmarkError(f"Error al consultar PostgreSQL: {exc}") from exc
    finally:
        db.close()

    if not rows:
        raise BenchmarkError(
            "No hay chunks de documentos COMPLETED y activos. "
            "Ejecute el benchmark después de ingerir documentos y esperar a COMPLETED."
        )

    candidates: list[Candidate] = []
    missing = {"u2t02": 0, "symmetric": 0, "e5": 0}
    for chunk, filename in rows:
        u2 = _vector(chunk.emb_u2t02, 768, f"emb_u2t02 chunk {chunk.id}")
        sym = _vector(chunk.emb_symmetric, 384, f"emb_symmetric chunk {chunk.id}")
        e5 = _vector(chunk.emb_e5, 768, f"emb_e5 chunk {chunk.id}")
        missing["u2t02"] += u2 is None
        missing["symmetric"] += sym is None
        missing["e5"] += e5 is None
        candidates.append(
            Candidate(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                filename=filename,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                u2t02=u2,
                symmetric=sym,
                e5=e5,
            )
        )

    missing_models = [name for name, count in missing.items() if count]
    if missing_models:
        details = ", ".join(f"{name}: {missing[name]} chunks" for name in missing_models)
        raise BenchmarkError(
            "Faltan embeddings almacenados requeridos por las configuraciones correctas: "
            f"{details}. No se generaron resultados ni se modificaron datos."
        )
    return candidates


def resolve_relevance(
    candidates: Sequence[Candidate],
    relevant: dict[tuple[str, int], int],
    query_id: str,
) -> dict[tuple[str, int], int]:
    """Resuelve etiquetas requeridas y falla si una referencia es inválida o ambigua."""
    resolved: dict[tuple[str, int], int] = {}
    candidate_keys = {(candidate.filename, candidate.chunk_index): candidate for candidate in candidates}

    for (label_filename, chunk_index), grade in relevant.items():
        exact_key = (label_filename, chunk_index)
        if exact_key in candidate_keys:
            resolved[exact_key] = max(resolved.get(exact_key, 0), grade)
            continue

        base_name = os.path.basename(label_filename)
        matches = sorted(
            {
                (candidate.filename, candidate.chunk_index)
                for candidate in candidates
                if candidate.chunk_index == chunk_index
                and os.path.basename(candidate.filename) == base_name
            }
        )
        if not matches:
            raise BenchmarkError(
                f"Relevancia inválida en consulta '{query_id}': no existe el chunk "
                f"'{label_filename}' / chunk_index={chunk_index} dentro del conjunto "
                "activo y COMPLETED."
            )
        if len(matches) > 1:
            rendered = ", ".join(f"{filename}#{index}" for filename, index in matches)
            raise BenchmarkError(
                f"Relevancia ambigua en consulta '{query_id}': "
                f"'{base_name}' / chunk_index={chunk_index} coincide con varios chunks: "
                f"{rendered}. Use el filename completo del corpus."
            )

        resolved[matches[0]] = max(resolved.get(matches[0], 0), grade)
    return resolved


def cosine_rank(query_vector: np.ndarray, vectors: Sequence[np.ndarray]) -> list[int]:
    query = np.asarray(query_vector, dtype=np.float64).reshape(-1)
    query_norm = np.linalg.norm(query)
    if query_norm == 0:
        raise BenchmarkError("La consulta produjo un vector de norma cero.")

    matrix = np.vstack(vectors)
    if matrix.shape[1] != query.size:
        raise BenchmarkError(
            f"Dimensión incompatible: consulta={query.size}, pasajes={matrix.shape[1]}"
        )
    norms = np.linalg.norm(matrix, axis=1)
    valid = norms > 0
    scores = np.full(matrix.shape[0], -np.inf, dtype=np.float64)
    scores[valid] = matrix[valid] @ query / (norms[valid] * query_norm)

    # Stable tie-break: the candidate is already sorted by chunk id.
    return sorted(range(len(vectors)), key=lambda i: (-scores[i], i))


def recall_at_k(ranked: Sequence[tuple[str, int]], relevant: dict[tuple[str, int], int], k: int) -> float:
    positive = {key for key, grade in relevant.items() if grade > 0}
    if not positive:
        return float("nan")
    retrieved = set(ranked[:k])
    return len(positive & retrieved) / len(positive)


def mrr_at_k(ranked: Sequence[tuple[str, int]], relevant: dict[tuple[str, int], int], k: int) -> float:
    positive = {key for key, grade in relevant.items() if grade > 0}
    if not positive:
        return float("nan")
    for rank, key in enumerate(ranked[:k], start=1):
        if key in positive:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(ranked: Sequence[tuple[str, int]], relevant: dict[tuple[str, int], int], k: int) -> float:
    positive_grades = [grade for grade in relevant.values() if grade > 0]
    if not positive_grades:
        return float("nan")

    dcg = 0.0
    for rank, key in enumerate(ranked[:k], start=1):
        grade = relevant.get(key, 0)
        if grade > 0:
            dcg += (2 ** grade - 1) / math.log2(rank + 1)

    ideal_grades = sorted(positive_grades, reverse=True)[:k]
    idcg = sum(
        (2 ** grade - 1) / math.log2(rank + 1)
        for rank, grade in enumerate(ideal_grades, start=1)
    )
    return dcg / idcg if idcg > 0 else 0.0


def aggregate_metrics(per_query: Iterable[dict[str, object]]) -> dict[str, float]:
    usable = [row for row in per_query if row["evaluated"] is True]
    if not usable:
        return {"recall_at5": float("nan"), "mrr_at10": float("nan"), "ndcg_at5": float("nan")}
    return {
        "recall_at5": sum(float(row["recall_at5"]) for row in usable) / len(usable),
        "mrr_at10": sum(float(row["mrr_at10"]) for row in usable) / len(usable),
        "ndcg_at5": sum(float(row["ndcg_at5"]) for row in usable) / len(usable),
    }


def rank_correct(
    candidates: Sequence[Candidate], query_vector: np.ndarray, model_name: str
) -> list[tuple[str, int]]:
    vectors: list[np.ndarray] = []
    for candidate in candidates:
        vector = getattr(candidate, model_name)
        if vector is None:
            raise BenchmarkError(f"No hay vector almacenado para {model_name} en chunk {candidate.chunk_id}")
        vectors.append(vector)
    indices = cosine_rank(query_vector, vectors)
    return [(candidates[index].filename, candidates[index].chunk_index) for index in indices]


def build_configurations(include_swapped: bool) -> dict[str, dict[str, object]]:
    configurations: dict[str, dict[str, object]] = {
        "u2t02": {"kind": "stored", "model_name": "u2t02"},
        "symmetric": {"kind": "stored", "model_name": "symmetric"},
        "e5_correct": {"kind": "stored", "model_name": "e5"},
        "e5_wrong_no_prefix": {"kind": "wrong_e5", "mode": E5Mode.NO_PREFIX},
    }
    if include_swapped:
        configurations["e5_wrong_swapped"] = {
            "kind": "wrong_e5",
            "mode": E5Mode.SWAPPED,
        }
    return configurations


def format_metric(value: float) -> str:
    if math.isnan(value):
        return "N/A"
    return f"{value:.6f}"


def write_outputs(
    table_path: Path,
    csv_path: Path,
    configurations: Sequence[str],
    aggregate_rows: dict[str, dict[str, float]],
    breakdown_rows: list[dict[str, object]],
) -> None:
    table_path.parent.mkdir(parents=True, exist_ok=True)
    csv_path.parent.mkdir(parents=True, exist_ok=True)

    fieldnames = [
        "scope",
        "scope_value",
        "model",
        "recall_at5",
        "mrr_at10",
        "ndcg_at5",
        "evaluated_queries",
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in breakdown_rows:
            writer.writerow(
                {
                    "scope": row["scope"],
                    "scope_value": row["scope_value"],
                    "model": row["model"],
                    "recall_at5": "" if math.isnan(float(row["recall_at5"])) else f'{float(row["recall_at5"]):.6f}',
                    "mrr_at10": "" if math.isnan(float(row["mrr_at10"])) else f'{float(row["mrr_at10"]):.6f}',
                    "ndcg_at5": "" if math.isnan(float(row["ndcg_at5"])) else f'{float(row["ndcg_at5"]):.6f}',
                    "evaluated_queries": row["evaluated_queries"],
                }
            )

    lines = [
        "# Benchmark comparativo de recuperación",
        "",
        "Métricas macro-promediadas sobre consultas con al menos una relevancia `grade > 0`. ",
        "Las consultas sin relevancias no se incluyen en agregados y se marcan `N/A`.",
        "",
        "## Resumen agregado",
        "",
        "| Configuración | Recall@5 | MRR@10 | nDCG@5 | Consultas evaluadas |",
        "|---|---:|---:|---:|---:|",
    ]
    for model in configurations:
        row = aggregate_rows[model]
        lines.append(
            f"| `{model}` | {format_metric(row['recall_at5'])} | "
            f"{format_metric(row['mrr_at10'])} | {format_metric(row['ndcg_at5'])} | "
            f"{int(row['evaluated_queries'])} |"
        )

    def append_breakdown(title: str, scope_name: str) -> None:
        rows = [row for row in breakdown_rows if row["scope"] == scope_name]
        if not rows:
            return
        lines.extend(["", f"## {title}", "", "| Alcance | Configuración | Recall@5 | MRR@10 | nDCG@5 | Consultas evaluadas |", "|---|---|---:|---:|---:|---:|"])
        for row in rows:
            lines.append(
                f"| {row['scope_value']} | `{row['model']}` | "
                f"{format_metric(float(row['recall_at5']))} | "
                f"{format_metric(float(row['mrr_at10']))} | "
                f"{format_metric(float(row['ndcg_at5']))} | "
                f"{int(row['evaluated_queries'])} |"
            )

    append_breakdown("Desglose por consulta", "query")
    append_breakdown("Desglose por tipo", "type")
    append_breakdown("Desglose por idioma", "language")

    table_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_benchmark(queries_path: Path, table_path: Path, csv_path: Path, include_swapped: bool) -> None:
    labeled_queries = load_queries(queries_path)
    candidates = load_candidates()
    configurations = build_configurations(include_swapped)

    candidate_vectors_by_config: dict[str, list[np.ndarray]] = {}

    per_query_rows: dict[str, list[dict[str, object]]] = {
        model: [] for model in configurations
    }

    for model_name, config in configurations.items():
        if config["kind"] == "wrong_e5":
            mode = config["mode"]
            try:
                candidate_vectors_by_config[model_name] = embedding_service.embed_passages(
                    [candidate.content for candidate in candidates],
                    EmbeddingModelKey.E5,
                    e5_mode=mode,
                )
            except OSError as exc:
                raise BenchmarkError(
                    f"No se pudo cargar el modelo E5 para {model_name}: {exc}"
                ) from exc

    for labeled in labeled_queries:
        resolved = resolve_relevance(candidates, labeled.relevant, labeled.query_id)
        positive_count = sum(1 for grade in resolved.values() if grade > 0)

        for model_name, config in configurations.items():
            if positive_count == 0:
                per_query_rows[model_name].append(
                    {
                        "query_id": labeled.query_id,
                        "query": labeled.query,
                        "type": labeled.query_type,
                        "language": labeled.language,
                        "evaluated": False,
                        "recall_at5": float("nan"),
                        "mrr_at10": float("nan"),
                        "ndcg_at5": float("nan"),
                    }
                )
                continue

            try:
                if config["kind"] == "stored":
                    if model_name == "e5_correct":
                        query_vector = embedding_service.embed_query(
                            labeled.query,
                            EmbeddingModelKey.E5,
                            e5_mode=E5Mode.CORRECT,
                        )
                    elif model_name == "u2t02":
                        query_vector = embedding_service.embed_query(
                            labeled.query,
                            EmbeddingModelKey.U2T02,
                        )
                    else:
                        query_vector = embedding_service.embed_query(
                            labeled.query,
                            EmbeddingModelKey.SYMMETRIC,
                        )
                    ranked = rank_correct(
                        candidates,
                        np.asarray(query_vector, dtype=np.float64),
                        str(config["model_name"]),
                    )
                else:
                    mode = config["mode"]
                    query_vector = embedding_service.embed_query(
                        labeled.query,
                        EmbeddingModelKey.E5,
                        e5_mode=mode,
                    )
                    indices = cosine_rank(
                        np.asarray(query_vector, dtype=np.float64),
                        candidate_vectors_by_config[model_name],
                    )
                    ranked = [
                        (candidates[index].filename, candidates[index].chunk_index)
                        for index in indices
                    ]
            except OSError as exc:
                raise BenchmarkError(f"No se pudo cargar el modelo para {model_name}: {exc}") from exc

            per_query_rows[model_name].append(
                {
                    "query_id": labeled.query_id,
                    "query": labeled.query,
                    "type": labeled.query_type,
                    "language": labeled.language,
                    "evaluated": True,
                    "recall_at5": recall_at_k(ranked, resolved, 5),
                    "mrr_at10": mrr_at_k(ranked, resolved, 10),
                    "ndcg_at5": ndcg_at_k(ranked, resolved, 5),
                }
            )

    breakdown_rows: list[dict[str, object]] = []
    aggregate_rows: dict[str, dict[str, float]] = {}

    for model_name in configurations:
        rows = per_query_rows[model_name]
        metrics = aggregate_metrics(rows)
        usable_count = sum(row["evaluated"] is True for row in rows)
        aggregate_rows[model_name] = {**metrics, "evaluated_queries": float(usable_count)}
        breakdown_rows.append(
            {
                "scope": "aggregate",
                "scope_value": "all",
                "model": model_name,
                **metrics,
                "evaluated_queries": usable_count,
            }
        )

        for labeled in labeled_queries:
            row = next(row for row in rows if row["query_id"] == labeled.query_id)
            breakdown_rows.append(
                {
                    "scope": "query",
                    "scope_value": labeled.query_id,
                    "model": model_name,
                    "recall_at5": row["recall_at5"],
                    "mrr_at10": row["mrr_at10"],
                    "ndcg_at5": row["ndcg_at5"],
                    "evaluated_queries": 1 if row["evaluated"] else 0,
                }
            )

        for scope_name, field_name in (("type", "type"), ("language", "language")):
            values = sorted({str(row[field_name]) for row in rows})
            for value in values:
                scoped = [row for row in rows if str(row[field_name]) == value]
                scoped_metrics = aggregate_metrics(scoped)
                breakdown_rows.append(
                    {
                        "scope": scope_name,
                        "scope_value": value,
                        "model": model_name,
                        **scoped_metrics,
                        "evaluated_queries": sum(row["evaluated"] is True for row in scoped),
                    }
                )

    write_outputs(table_path, csv_path, list(configurations), aggregate_rows, breakdown_rows)
    print(f"Benchmark completado: {len(candidates)} chunks candidatos, {len(labeled_queries)} consultas.")
    print(f"Tabla Markdown: {table_path}")
    print(f"Tabla CSV: {csv_path}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Evalúa búsqueda vectorial con pgvector y embeddings almacenados/recalculados.",
        epilog="Ejemplo Docker: docker compose exec -T api python scripts/run_benchmark.py --queries /app/benchmark/preliminary_queries.json",
    )
    parser.add_argument("--queries", type=Path, default=DEFAULT_QUERIES, help="Ruta al JSON etiquetado (por defecto: benchmark/labeled_queries.json)")
    parser.add_argument("--table", type=Path, default=DEFAULT_TABLE, help="Salida Markdown")
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV, help="Salida CSV")
    parser.add_argument("--no-swapped", action="store_true", help="Omite la variante E5 SWAPPED")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        run_benchmark(
            queries_path=args.queries,
            table_path=args.table,
            csv_path=args.csv,
            include_swapped=not args.no_swapped,
        )
        return 0
    except BenchmarkError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
