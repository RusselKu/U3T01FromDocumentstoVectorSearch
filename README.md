# U3T01: From Documents to Vector Search

Asynchronous Document Intelligence Pipeline + PostgreSQL `pgvector` Multi-Model Vector Search + OpenAI-Compatible RAG Agent.

## Architecture
- **Ingestion & Parsing (U1T02 base)**: FastAPI + Celery + Redis + Claim-Check Pattern + PyMuPDF / Tesseract OCR (`spa+eng`) / `python-docx`.
- **Chunking (Part 1)**: Overlapping word windows (`200` words, `40` words overlap).
- **Vector Store (Part 2)**: PostgreSQL 16 + `pgvector` (`pgvector/pgvector:pg16`) with typed fixed-dimension vector columns and `ON DELETE CASCADE`.
- **3 Embedding Models (Part 4)**:
  1. `u2t02`: `RusselKuAguilar/simcse-bert-uncased-unsup` (768d, symmetric)
  2. `symmetric`: `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (384d, symmetric)
  3. `e5`: `intfloat/multilingual-e5-base` (768d, asymmetric: `"passage: "` for chunks, `"query: "` for queries)
- **RAG Agent (Part 7)**: OpenAI-compatible tool-calling loop over `/api/v1/search` with mandatory document + chunk citations.

## Quick Start
1. Copy `.env.example` to `.env` and set your `LLM_API_KEY` (never commit `.env`):
   ```bash
   cp .env.example .env
   ```
2. Start the full stack:
   ```bash
   docker compose up --build -d
   ```
3. Access services:
   - **Web UI**: http://localhost:8000
   - **OpenAPI Docs**: http://localhost:8000/docs
   - **Celery Flower**: http://localhost:5555 (`admin` / `admin`)
   - **PostgreSQL + pgvector**: `localhost:5432` (`postgres` / `postgres`, db `vector_search`)

> **Note:** On first document ingestion or search, the three Hugging Face models are downloaded into the shared Docker volume `hf_cache` so subsequent restarts do not re-download them.

## Team & Parallel Workflow
- **AI Agents & Engineering Rules**: Read [AGENTS.md](AGENTS.md) first (architecture, critical pinned versions, file ownership, CI commands).
- **Per-Member Task Specs & Prompts**: See [docs/TEAM_TASKS.md](docs/TEAM_TASKS.md) (Bianca, Rivaldo, Damian, Jona).
- **Git Branch Flow**: See [CONTRIBUTING.md](CONTRIBUTING.md).
