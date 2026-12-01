#!/usr/bin/env python3
"""
Upload all supported documents from `corpus/` into the U3T01 async pipeline,
wait until every job finishes (COMPLETED/FAILED), and optionally export the
indexed chunks to `benchmark/corpus_chunks.json` for relevance judging (Part 5).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx

SUPPORTED_EXTS = {".pdf", ".txt", ".docx", ".png", ".jpg", ".jpeg"}


def ingest_corpus(corpus_dir: Path, api_url: str, timeout_sec: int = 300) -> list[dict]:
    files = sorted(
        p for p in corpus_dir.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS
    )
    if not files:
        raise SystemExit(f"No supported documents found in {corpus_dir}")

    print(f"Uploading {len(files)} documents from {corpus_dir} to {api_url} ...")
    job_ids: list[tuple[str, str]] = []

    with httpx.Client(base_url=api_url, timeout=60.0) as client:
        for path in files:
            with path.open("rb") as fh:
                resp = client.post(
                    "/api/v1/documents/upload",
                    files={"file": (path.name, fh, "application/octet-stream")},
                )
            resp.raise_for_status()
            data = resp.json()
            job_ids.append((data["job_id"], path.name))
            print(f"  [ENQUEUED] {path.name} -> {data['job_id']}")

        deadline = time.time() + timeout_sec
        pending = dict(job_ids)
        completed: list[dict] = []

        while pending and time.time() < deadline:
            for job_id in list(pending.keys()):
                r = client.get(f"/api/v1/jobs/{job_id}")
                r.raise_for_status()
                job = r.json()
                if job["status"] in ("COMPLETED", "FAILED"):
                    name = pending.pop(job_id)
                    completed.append(job)
                    print(
                        f"  [{job['status']}] {name} | chunks={job['chunk_count']} | "
                        f"duration={job['processing_duration_sec']}s"
                    )
            if pending:
                time.sleep(2.0)

        if pending:
            raise SystemExit(f"Timed out waiting for jobs: {list(pending.values())}")

    return completed


def export_chunks_catalog(output_path: Path) -> int:
    project_root = Path(__file__).resolve().parents[1]
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))

    from app.db.models import DocumentChunk, DocumentJob, JobStatus  # noqa: E402
    from app.db.session import SessionLocal  # noqa: E402

    with SessionLocal() as db:
        rows = (
            db.query(DocumentChunk, DocumentJob.filename)
            .join(DocumentJob, DocumentChunk.document_id == DocumentJob.id)
            .filter(DocumentJob.is_active.is_(True), DocumentJob.status == JobStatus.COMPLETED)
            .order_by(DocumentJob.filename.asc(), DocumentChunk.chunk_index.asc())
            .all()
        )
        catalog = [
            {
                "chunk_id": chunk.id,
                "filename": filename,
                "chunk_index": chunk.chunk_index,
                "word_count": chunk.word_count,
                "content": chunk.content,
            }
            for chunk, filename in rows
        ]

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(catalog, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Exported {len(catalog)} chunks to {output_path}")
    return len(catalog)


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest definitive U3T01 corpus.")
    parser.add_argument("--corpus-dir", type=Path, default=Path("corpus"))
    parser.add_argument("--api-url", default="http://localhost:8000")
    parser.add_argument("--export-chunks", type=Path, default=None)
    args = parser.parse_args()

    results = ingest_corpus(args.corpus_dir, args.api_url)
    failed = [r for r in results if r["status"] != "COMPLETED"]
    if failed:
        raise SystemExit(f"{len(failed)} job(s) failed: {[f['filename'] for f in failed]}")

    total_chunks = sum(r["chunk_count"] for r in results)
    print(f"All {len(results)} documents COMPLETED ({total_chunks} total chunks).")

    if args.export_chunks is not None:
        export_chunks_catalog(args.export_chunks)


if __name__ == "__main__":
    main()
