import os
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    PROJECT_NAME: str = "U3T01: From Documents to Vector Search"
    API_V1_STR: str = "/api/v1"
    DEBUG: bool = True

    # Database (PostgreSQL 16 + pgvector)
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL",
        "postgresql://postgres:postgres@localhost:5432/vector_search",
    )

    # Redis & Celery
    REDIS_HOST: str = os.getenv("REDIS_HOST", "localhost")
    REDIS_PORT: int = int(os.getenv("REDIS_PORT", 6379))
    CELERY_BROKER_URL: str = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0")
    CELERY_RESULT_BACKEND: str = os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/1")

    # Storage & Upload Limits
    STORAGE_DIR: str = os.getenv("STORAGE_DIR", "./storage")
    MAX_UPLOAD_SIZE_MB: int = int(os.getenv("MAX_UPLOAD_SIZE_MB", 25))
    ALLOWED_EXTENSIONS: set[str] = {"pdf", "png", "jpg", "jpeg", "txt", "docx"}

    # Chunking Strategy (Part 1 - Single declared configuration)
    CHUNK_SIZE_WORDS: int = int(os.getenv("CHUNK_SIZE_WORDS", 200))
    CHUNK_OVERLAP_WORDS: int = int(os.getenv("CHUNK_OVERLAP_WORDS", 40))

    # Embedding Models (Part 4)
    MODEL_U2T02_ID: str = os.getenv(
        "MODEL_U2T02_ID",
        "RusselKuAguilar/simcse-bert-uncased-unsup",
    )
    MODEL_SYMMETRIC_ID: str = os.getenv(
        "MODEL_SYMMETRIC_ID",
        "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
    )
    MODEL_E5_ID: str = os.getenv(
        "MODEL_E5_ID",
        "intfloat/multilingual-e5-base",
    )
    EMBEDDING_DEVICE: str = os.getenv("EMBEDDING_DEVICE", "cpu")
    EMBEDDING_BATCH_SIZE: int = int(os.getenv("EMBEDDING_BATCH_SIZE", 16))
    EMBEDDING_NUM_THREADS: int = int(os.getenv("EMBEDDING_NUM_THREADS", 2))
    EMBEDDING_QUERY_CACHE_SIZE: int = int(os.getenv("EMBEDDING_QUERY_CACHE_SIZE", 256))
    HF_TOKEN: str = os.getenv("HF_TOKEN", "")

    # RAG Agent (Part 7 - OpenAI-compatible API with tool calling)
    LLM_API_KEY: str = os.getenv("LLM_API_KEY", "")
    LLM_BASE_URL: str = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")
    LLM_MODEL: str = os.getenv("LLM_MODEL", "gpt-4o-mini")
    AGENT_TEMPERATURE: float = float(os.getenv("AGENT_TEMPERATURE", 0.2))
    AGENT_MAX_TOOL_CALLS: int = int(os.getenv("AGENT_MAX_TOOL_CALLS", 4))
    AGENT_TOP_K: int = int(os.getenv("AGENT_TOP_K", 5))
    AGENT_DEFAULT_SEARCH_MODEL: str = os.getenv("AGENT_DEFAULT_SEARCH_MODEL", "e5")

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
