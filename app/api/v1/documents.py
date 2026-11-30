import logging
import os
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.core.claim_check import validate_and_save_upload
from app.db.models import DocumentChunk, DocumentJob, JobStatus
from app.db.session import get_db
from app.schemas.document import (
    DocumentDeleteResponse,
    DocumentLifecycleResponse,
    DocumentUploadResponse,
    JobListResponse,
    JobResultResponse,
    JobStatusResponse,
)
from app.tasks.tasks import process_document_job

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post(
    "/documents/upload",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Upload document for async parsing, chunking, and 3-model embedding",
)
def upload_document(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    job_id, filename, file_format, file_size_bytes, storage_path = validate_and_save_upload(file)

    new_job = DocumentJob(
        id=job_id,
        filename=filename,
        file_format=file_format,
        file_size_bytes=file_size_bytes,
        storage_path=storage_path,
        status=JobStatus.PENDING,
        is_active=True,
        chunk_count=0,
        progress_percent=0,
        status_message="Documento recibido y encolado.",
    )
    db.add(new_job)
    db.commit()

    process_document_job.delay(job_id)

    return DocumentUploadResponse(
        job_id=job_id,
        filename=filename,
        file_format=file_format,
        file_size_bytes=file_size_bytes,
        status=JobStatus.PENDING,
        is_active=True,
        status_message="Trabajo encolado exitosamente.",
        claim_check_url=f"/api/v1/jobs/{job_id}",
    )


@router.get(
    "/jobs/{job_id}",
    response_model=JobStatusResponse,
    summary="Get document ingestion job status and lifecycle state",
)
def get_job_status(job_id: str, db: Session = Depends(get_db)):
    job = db.query(DocumentJob).filter(DocumentJob.id == job_id).first()
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Trabajo con ID '{job_id}' no encontrado.",
        )
    return job


@router.get(
    "/jobs/{job_id}/result",
    response_model=JobResultResponse,
    summary="Get extracted text and metadata for a completed document job",
)
def get_job_result(job_id: str, db: Session = Depends(get_db)):
    job = db.query(DocumentJob).filter(DocumentJob.id == job_id).first()
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Trabajo con ID '{job_id}' no encontrado.",
        )

    if job.status in (JobStatus.PENDING, JobStatus.PROCESSING):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"El trabajo todavía está en proceso "
                f"(Estado: {job.status.value}, Avance: {job.progress_percent}%)."
            ),
        )

    return JobResultResponse(
        job_id=job.id,
        filename=job.filename,
        status=job.status,
        is_active=job.is_active,
        chunk_count=job.chunk_count,
        extracted_text=job.extracted_text,
        extracted_metadata=job.extracted_metadata,
        completed_at=job.completed_at,
        error_message=job.error_message,
    )


@router.get(
    "/jobs",
    response_model=JobListResponse,
    summary="List all registered documents with processing and active states",
)
def list_jobs(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    total = db.query(DocumentJob).count()
    jobs = (
        db.query(DocumentJob)
        .order_by(DocumentJob.created_at.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    return JobListResponse(total=total, jobs=jobs)


# ---------------------------------------------------------------------------
# Lifecycle Endpoints — Assigned to Bianca (Phase 2)
# ---------------------------------------------------------------------------


def _get_job_or_404(db: Session, job_id: str) -> DocumentJob:
    job = db.query(DocumentJob).filter(DocumentJob.id == job_id).first()
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Documento con ID '{job_id}' no encontrado.",
        )
    return job


def _remove_file_if_exists(path: Optional[str]) -> bool:
    """Remove a file from storage; missing files are not an error (idempotent cleanup)."""
    if not path:
        return False
    try:
        os.remove(path)
        return True
    except FileNotFoundError:
        return False
    except OSError as exc:
        logger.warning("No se pudo borrar el archivo '%s': %s", path, exc)
        return False


@router.patch(
    "/documents/{job_id}/deactivate",
    response_model=DocumentLifecycleResponse,
    summary="[Bianca] Deactivate document (exclude from search without deleting vectors)",
)
def deactivate_document(job_id: str, db: Session = Depends(get_db)):
    """
    Soft-disable: only flips `document_jobs.is_active`. Chunks and the 3 embedding
    columns in `document_chunks` stay untouched, so search simply filters them out.
    """
    job = _get_job_or_404(db, job_id)
    was_active = job.is_active
    job.is_active = False
    db.commit()
    db.refresh(job)
    message = (
        "Documento desactivado: ya no aparece en búsquedas; chunks y embeddings se conservan."
        if was_active
        else "El documento ya estaba inactivo."
    )
    return DocumentLifecycleResponse(
        job_id=job.id, filename=job.filename, is_active=job.is_active, message=message
    )


@router.patch(
    "/documents/{job_id}/activate",
    response_model=DocumentLifecycleResponse,
    summary="[Bianca] Reactivate document (re-enable in search without reprocessing)",
)
def activate_document(job_id: str, db: Session = Depends(get_db)):
    """
    Re-enable: flips `is_active` back to True. Nothing is re-enqueued or re-embedded;
    the stored vectors are reused as-is.
    """
    job = _get_job_or_404(db, job_id)
    was_active = job.is_active
    job.is_active = True
    db.commit()
    db.refresh(job)
    if was_active:
        message = "El documento ya estaba activo."
    elif job.status != JobStatus.COMPLETED:
        message = (
            f"Documento reactivado (estado {job.status.value}): aparecerá en búsquedas "
            "cuando termine de procesarse."
        )
    else:
        message = "Documento reactivado: vuelve a aparecer en búsquedas sin reprocesar."
    return DocumentLifecycleResponse(
        job_id=job.id, filename=job.filename, is_active=job.is_active, message=message
    )


@router.delete(
    "/documents/{job_id}",
    response_model=DocumentDeleteResponse,
    summary="[Bianca] Delete document together with its chunks, embeddings, and stored file",
)
def delete_document(job_id: str, db: Session = Depends(get_db)):
    """
    Hard delete: removes the `document_jobs` row; PostgreSQL removes every
    `document_chunks` row (and its 3 embeddings) via ON DELETE CASCADE. Then the
    uploaded binary and the extracted .txt are removed from storage.
    """
    job = _get_job_or_404(db, job_id)
    deleted_chunks = (
        db.query(func.count(DocumentChunk.id)).filter(DocumentChunk.document_id == job.id).scalar()
        or 0
    )
    storage_path = job.storage_path
    extracted_path = os.path.join(settings.STORAGE_DIR, "extracted", f"{job.id}.txt")
    filename = job.filename

    db.delete(job)
    db.commit()

    removed_files = sum(
        _remove_file_if_exists(path) for path in (storage_path, extracted_path)
    )
    return DocumentDeleteResponse(
        job_id=job_id,
        deleted_chunks=int(deleted_chunks),
        message=(
            f"Documento '{filename}' eliminado con {deleted_chunks} chunks y sus embeddings; "
            f"{removed_files} archivo(s) borrado(s) de storage."
        ),
    )
