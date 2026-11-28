# Guía de Trabajo en Paralelo — Equipo U3T01

## Flujo Git
- `main`: Rama estable lista para entrega (solo merges aprobados desde `dev`).
- `dev`: Rama de integración del equipo.
- Ramas de trabajo:
  - Bianca: `feature/bianca-lifecycle-ui`
  - Rivaldo: `feature/rivaldo-rag-agent`
  - Damian: `feature/damian-benchmark-sql`
  - Jona: `feature/jona-queries-qa-report`

```bash
git checkout dev
git pull origin dev
git checkout -b feature/<tu-nombre>-<modulo>
```

## Dónde trabaja cada integrante (Cero Conflictos)
- **Russel (Fase 1 completada)**: `docker-compose.yml`, `Dockerfile`, `requirements.txt`, `db/init.sql`, `app/config.py`, `app/db/*`, `app/services/chunker.py`, `app/services/embedder.py`, `app/tasks/tasks.py`, `.github/workflows/ci.yml`.
- **Bianca**:
  - `app/api/v1/documents.py` (endpoints `deactivate`, `activate`, `delete`)
  - `app/api/v1/search.py` (endpoint `POST /api/v1/search`)
  - `app/static/*` (controles de ciclo de vida + panel de búsqueda + panel del agente)
  - `tests/test_lifecycle_and_search.py`
- **Rivaldo**:
  - `app/services/agent.py` (loop de tool calling OpenAI-compatible)
  - `app/api/v1/agent.py` (endpoint `POST /api/v1/agent/ask`)
  - `tests/test_agent_loop.py`
- **Damian**:
  - `scripts/run_benchmark.py` (evalúa `u2t02`, `symmetric`, `e5` correcto y `e5` erróneo usando `E5Mode.NO_PREFIX` / `E5Mode.SWAPPED`)
  - `scripts/sql_analysis.sql` (conteo de vectores, tamaño de tabla, `EXPLAIN ANALYZE` normal vs `is_active = TRUE`)
- **Jona**:
  - `benchmark/labeled_queries.json` y `benchmark/JUDGING_PROTOCOL.md` (≥20 queries)
  - `docs/REPORT.md` (compilación final + nombres completos de los 5 integrantes)
  - QA manual y capturas de evidencia.

## Reglas de Seguridad
- **NUNCA** subir `.env` ni claves API (`LLM_API_KEY`, `HF_TOKEN`) en commits ni en el reporte.
- Mantener **todas** las dependencias en `requirements.txt` fijadas con `==`.
