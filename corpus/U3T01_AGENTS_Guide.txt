# AGENTS.md — Guía para Agentes de IA y Desarrolladores (U3T01)

Este archivo define el contexto técnico, reglas estrictas y límites de propiedad de archivos para que cualquier agente de IA o integrante del equipo trabaje en paralelo **sin romper la base ni generar conflictos de merge**.

---

## 1. Contexto del Proyecto
- **Asignación**: `U3T01: From Documents to Vector Search` (ver `U3T01.pdf` en la raíz).
- **Base ya implementada y verificada (Fase 1 — Russel)**:
  - Stack Docker Compose (`docker-compose.yml`, `Dockerfile` único con `torch==2.11.0` CPU-only).
  - PostgreSQL 16 + `pgvector` (`pgvector/pgvector:pg16`, extensión `vector` habilitada en `db/init.sql` y `app/db/session.py`).
  - Pipeline asíncrono completo en Celery (`app/tasks/tasks.py`): `parse -> chunk -> embed (3 modelos) -> bulk insert en pgvector`.
  - Esquema `app/db/models.py`:
    - `document_jobs`: registro de documentos con `status`, `is_active` (bool), `chunk_count`, `extracted_text`, `extracted_metadata`.
    - `document_chunks`: `document_id` (FK con `ON DELETE CASCADE`), `chunk_index`, `content`, `word_count`, `emb_u2t02 Vector(768)`, `emb_symmetric Vector(384)`, `emb_e5 Vector(768)`.
  - Chunking (`app/services/chunker.py`): **una sola estrategia declarada** (200 palabras, overlap 40 palabras). **NO hacer sweep de parámetros.**
  - Embeddings (`app/services/embedder.py`):
    1. `u2t02`: `RusselKuAguilar/simcse-bert-uncased-unsup` (768d, simétrico, BERT-base CLS, entrenado en SNLI inglés, max 64 tokens).
    2. `symmetric`: `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (384d, simétrico).
    3. `e5`: `intfloat/multilingual-e5-base` (768d, asimétrico: `"passage: "` al indexar chunks, `"query: "` al buscar). También soporta `E5Mode.NO_PREFIX` y `E5Mode.SWAPPED` exclusivamente para el benchmark.

---

## 2. Reglas Inquebrantables (NO romper)
1. **Versiones críticas en `requirements.txt`**:
   - **TODAS** las dependencias deben ir pineadas con `==` (verificado por `tests/test_requirements_pinned.py`).
   - **NO bajar** `sentence-transformers==6.1.0`, `transformers==5.18.0` ni `torch==2.11.0`: el modelo `RusselKuAguilar/simcse-bert-uncased-unsup` fue exportado con `sentence-transformers 6.1.0` y falla en versiones 3.x/4.x.
   - **NO quitar** `kombu==5.4.2` mientras `redis==5.2.1` esté activo (Celery 5.4 + Kombu nuevo exige `redis>=6.1.0` y rompe `worker` y `flower`).
2. **Seguridad**:
   - **NUNCA** commitear `.env` ni escribir claves (`LLM_API_KEY`, `HF_TOKEN`) en código, tests o reportes.
   - Usar siempre `app.config.settings` (lee desde `.env`).
3. **Semántica obligatoria de U3T01**:
   - **Desactivar** (`is_active = False`): el documento NO debe aparecer en resultados de búsqueda, pero sus chunks y embeddings NO se borran.
   - **Reactivar** (`is_active = True`): vuelve a aparecer en búsquedas **sin reprocesar**.
   - **Eliminar**: borra `DocumentJob` (PostgreSQL elimina `document_chunks` y embeddings vía `ON DELETE CASCADE`) y borra el archivo físico en `storage/`.
   - **Agente RAG (Parte 7)**: usar API OpenAI-compatible con tool calling sobre búsqueda vectorial; **toda afirmación del corpus debe citar documento y chunk**.
   - **Configuración errónea de E5 (Parte 4)**: solo existe en el benchmark (`scripts/`), **NO** necesita exponerse en la interfaz web.
4. **CI (`.github/workflows/ci.yml`)**:
   - Antes de abrir PR a `dev`, correr:
     ```bash
     docker compose config -q
     docker compose exec -T api sh -c "ruff check app tests && pytest -v"
     ```
   - Si agregas tests que importen módulos del proyecto, asegúrate de que los tests ejecutados por CI no requieran GPU, descarga de modelos ni `LLM_API_KEY` real (usa mocks para LLM/modelos pesados).

---

## 3. Propiedad de Archivos por Integrante (Cero Conflictos)

> **Regla**: Cada integrante trabaja en su rama `feature/<nombre>-<modulo>` creada desde `dev` y modifica **únicamente** sus archivos asignados. Si necesitas cambiar un archivo compartido (`app/db/models.py`, `docker-compose.yml`, `requirements.txt`), coordínalo con Russel antes.

| Integrante | Rama | Archivos que edita / crea | NO tocar |
| :--- | :--- | :--- | :--- |
| **Bianca** | `feature/bianca-lifecycle-ui` | `app/api/v1/documents.py` (endpoints `deactivate`, `activate`, `delete`), `app/api/v1/search.py` (`POST /search`), `app/static/*`, `tests/test_lifecycle_and_search.py` | `app/api/v1/agent.py`, `app/tasks/tasks.py`, `scripts/*` |
| **Rivaldo** | `feature/rivaldo-rag-agent` | `app/services/agent.py` (nuevo), `app/api/v1/agent.py` (`POST /agent/ask`), `tests/test_agent_loop.py`, `docs/part7_agent_comparison.md` | `app/api/v1/documents.py`, `app/static/*`, `scripts/*` |
| **Damian** | `feature/damian-benchmark-sql` | `scripts/run_benchmark.py`, `scripts/sql_analysis.sql`, `benchmark/results/*`, `docs/part6_analysis.md` | `app/api/v1/*`, `app/static/*` |
| **Jona** | `feature/jona-queries-qa-report` | `benchmark/labeled_queries.json`, `benchmark/JUDGING_PROTOCOL.md`, `docs/REPORT.md`, `docs/QA_EVIDENCE.md` | `app/*`, `Dockerfile`, `docker-compose.yml` |

Ver especificaciones completas y criterios de aceptación en `docs/TEAM_TASKS.md`.

---

## 4. Comandos Útiles de Desarrollo

```bash
# Levantar stack completo (PostgreSQL pgvector, Redis, API, Worker, Flower)
cp .env.example .env   # llenar LLM_API_KEY
docker compose up --build -d

# Verificar salud y modelos
curl http://localhost:8000/health
curl http://localhost:8000/api/v1/models

# Subir un documento de prueba
curl -X POST http://localhost:8000/api/v1/documents/upload -F "file=@U3T01.pdf"

# Inspeccionar PostgreSQL + pgvector
docker compose exec postgres psql -U postgres -d vector_search

# Ver logs en vivo
docker compose logs -f api worker
```
