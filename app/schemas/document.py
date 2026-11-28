from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict

from app.db.models import JobStatus


class DocumentUploadResponse(BaseModel):
    job_id: str
    filename: str
    file_format: str
    file_size_bytes: int
    status: JobStatus
    is_active: bool = True
    status_message: str
    claim_check_url: str


class JobStatusResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: str
    filename: str
    file_format: str
    file_size_bytes: int
    status: JobStatus
    is_active: bool
    chunk_count: int
    progress_percent: int
    status_message: str
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    processing_duration_sec: Optional[float] = None
    error_message: Optional[str] = None


class JobResultResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    job_id: str
    filename: str
    status: JobStatus
    is_active: bool
    chunk_count: int
    extracted_text: Optional[str] = None
    extracted_metadata: Optional[Dict[str, Any]] = None
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None


class JobListResponse(BaseModel):
    total: int
    jobs: List[JobStatusResponse]


class DocumentLifecycleResponse(BaseModel):
    job_id: str
    filename: str
    is_active: bool
    message: str


class DocumentDeleteResponse(BaseModel):
    job_id: str
    deleted_chunks: int
    message: str
