from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.core.claim_check import validate_and_save_upload
from app.db.models import DocumentJob, JobStatus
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


@router.patch(
    "/documents/{job_id}/deactivate",
    response_model=DocumentLifecycleResponse,
    summary="[Bianca] Deactivate document (exclude from search without deleting vectors)",
)
def deactivate_document(job_id: str, db: Session = Depends(get_db)):
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="TODO (Bianca): Set DocumentJob.is_active = False without modifying chunks.",
    )


@router.patch(
    "/documents/{job_id}/activate",
    response_model=DocumentLifecycleResponse,
    summary="[Bianca] Reactivate document (re-enable in search without reprocessing)",
)
def activate_document(job_id: str, db: Session = Depends(get_db)):
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="TODO (Bianca): Set DocumentJob.is_active = True without reprocessing.",
    )


@router.delete(
    "/documents/{job_id}",
    response_model=DocumentDeleteResponse,
    summary="[Bianca] Delete document together with its chunks, embeddings, and stored file",
)
def delete_document(job_id: str, db: Session = Depends(get_db)):
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="TODO (Bianca): Delete DocumentJob (cascades chunks/embeddings) and remove file.",
    )
