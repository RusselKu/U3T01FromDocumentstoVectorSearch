import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.v1.router import api_router
from app.config import settings
from app.db.session import init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        init_db()
        print("PostgreSQL + pgvector initialized successfully.")
    except Exception as e:
        print(f"Warning initializing DB: {e}")

    os.makedirs(os.path.join(settings.STORAGE_DIR, "uploads"), exist_ok=True)
    os.makedirs(os.path.join(settings.STORAGE_DIR, "extracted"), exist_ok=True)
    yield


app = FastAPI(
    title=settings.PROJECT_NAME,
    description=(
        "U3T01: Asynchronous Document Intelligence Pipeline + pgvector Multi-Model Search + RAG Agent."
    ),
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.API_V1_STR)

static_dir = os.path.join(os.path.dirname(__file__), "static")
if os.path.exists(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")


@app.get("/", include_in_schema=False)
def read_root():
    index_path = os.path.join(static_dir, "index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path)
    return {"message": f"{settings.PROJECT_NAME} API is running."}


@app.get("/health", tags=["Health Check"])
def health_check():
    return {
        "status": "healthy",
        "service": settings.PROJECT_NAME,
        "api_version": "v2.0.0",
    }
