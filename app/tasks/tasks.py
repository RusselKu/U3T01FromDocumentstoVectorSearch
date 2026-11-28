import os
import time
from datetime import datetime

from celery.utils.log import get_task_logger

from app.config import settings
from app.db.models import DocumentChunk, DocumentJob, JobStatus
from app.db.session import get_db_context
from app.services.chunker import chunk_text
from app.services.embedder import EmbeddingModelKey, embedding_service
from app.services.extractor import extract_text_from_file
from app.services.metadata import extract_document_metadata
from app.tasks.celery_app import celery_app

logger = get_task_logger(__name__)


@celery_app.task(bind=True, max_retries=3, default_retry_delay=10)
def process_document_job(self, job_id: str):
    """
    Asynchronous document ingestion pipeline (U3T01 Part 2):
    1. Parse document into plain text (PyMuPDF / Tesseract OCR / python-docx / TXT).
    2. Compute document metadata.
    3. Chunk extracted text using Part 1 declared strategy.
    4. Embed all chunks with all 3 models (U2T02, Symmetric, E5 with "passage: ").
    5. Persist chunks and vectors atomically into PostgreSQL + pgvector.
    """
    logger.info(f"Starting async ingestion pipeline for Job ID: {job_id}")
    start_time = time.time()

    with get_db_context() as db:
        job = db.query(DocumentJob).filter(DocumentJob.id == job_id).first()
        if not job:
            logger.error(f"Job ID {job_id} not found in database.")
            return

        try:
            # 1. Mark PROCESSING
            job.status = JobStatus.PROCESSING
            job.started_at = datetime.utcnow()
            job.progress_percent = 15
            job.status_message = "Validando archivo en worker..."
            db.commit()

            if not os.path.exists(job.storage_path):
                raise FileNotFoundError(f"Physical file not found at {job.storage_path}")

            # 2. Parse & OCR
            job.progress_percent = 35
            job.status_message = "Extrayendo texto (parsing / OCR)..."
            db.commit()

            extracted_text, parser_used = extract_text_from_file(
                job.storage_path, job.file_format
            )
            extracted_metadata = extract_document_metadata(
                file_path=job.storage_path,
                extracted_text=extracted_text,
                parser_used=parser_used,
                file_size_bytes=job.file_size_bytes,
            )

            # Save plain-text copy to shared storage
            extracted_dir = os.path.join(settings.STORAGE_DIR, "extracted")
            os.makedirs(extracted_dir, exist_ok=True)
            result_file_path = os.path.join(extracted_dir, f"{job_id}.txt")
            with open(result_file_path, "w", encoding="utf-8") as rf:
                rf.write(extracted_text)

            # 3. Chunking (Part 1)
            job.progress_percent = 55
            job.status_message = "Segmentando texto en chunks..."
            db.commit()

            chunks = chunk_text(extracted_text)
            chunk_texts = [c.content for c in chunks]

            # 4. Multi-model embeddings (Part 4)
            job.progress_percent = 75
            job.status_message = f"Generando embeddings (3 modelos) para {len(chunks)} chunks..."
            db.commit()

            embeddings_by_model = (
                embedding_service.embed_passages_all_models(chunk_texts)
                if chunk_texts
                else {
                    EmbeddingModelKey.U2T02: [],
                    EmbeddingModelKey.SYMMETRIC: [],
                    EmbeddingModelKey.E5: [],
                }
            )

            # 5. Store chunks & embeddings in pgvector (idempotent on retry)
            job.progress_percent = 92
            job.status_message = "Almacenando chunks y vectores en pgvector..."
            db.commit()

            db.query(DocumentChunk).filter(DocumentChunk.document_id == job_id).delete()

            chunk_rows = [
                DocumentChunk(
                    document_id=job_id,
                    chunk_index=c.chunk_index,
                    content=c.content,
                    word_count=c.word_count,
                    char_start=c.char_start,
                    char_end=c.char_end,
                    emb_u2t02=embeddings_by_model[EmbeddingModelKey.U2T02][idx],
                    emb_symmetric=embeddings_by_model[EmbeddingModelKey.SYMMETRIC][idx],
                    emb_e5=embeddings_by_model[EmbeddingModelKey.E5][idx],
                )
                for idx, c in enumerate(chunks)
            ]
            if chunk_rows:
                db.bulk_save_objects(chunk_rows)

            # 6. Mark COMPLETED
            duration = round(time.time() - start_time, 3)
            job.status = JobStatus.COMPLETED
            job.progress_percent = 100
            job.status_message = f"Indexado con éxito ({len(chunk_rows)} chunks, 3 modelos)."
            job.chunk_count = len(chunk_rows)
            job.extracted_text = extracted_text
            job.extracted_metadata = extracted_metadata
            job.completed_at = datetime.utcnow()
            job.processing_duration_sec = duration
            db.commit()

            logger.info(
                f"Job ID {job_id} completed in {duration}s ({len(chunk_rows)} chunks indexed)."
            )

        except Exception as exc:
            db.rollback()
            logger.error(f"Error processing Job ID {job_id}: {exc}", exc_info=True)

            job = db.query(DocumentJob).filter(DocumentJob.id == job_id).first()
            if job:
                job.status = JobStatus.FAILED
                job.progress_percent = 100
                job.status_message = "El procesamiento del documento ha fallado."
                job.error_message = str(exc)
                job.completed_at = datetime.utcnow()
                db.commit()
