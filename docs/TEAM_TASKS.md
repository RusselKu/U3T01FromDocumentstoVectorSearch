# Guía Detallada de Tareas por Integrante (U3T01)

> **Para humanos y agentes de IA**: Antes de empezar, lee `AGENTS.md` en la raíz del repositorio y crea tu rama desde `dev`:
> ```bash
> git checkout dev && git pull origin dev
> git checkout -b feature/<tu-nombre>-<modulo>
> ```

---

## 1. Bianca — Ciclo de Vida, Búsqueda Vectorial e Interfaz Web (Partes 2 y 3)
- **Rama**: `feature/bianca-lifecycle-ui`
- **Archivos**: `app/api/v1/documents.py`, `app/api/v1/search.py`, `app/static/index.html`, `app/static/app.js`, `app/static/style.css`, `tests/test_lifecycle_and_search.py`

### Tareas concretas
1. **Ciclo de vida en `app/api/v1/documents.py`** (los stubs ya están creados con sus schemas Pydantic):
   - `PATCH /api/v1/documents/{job_id}/deactivate`: poner `job.is_active = False`, commit, devolver `DocumentLifecycleResponse`. **No tocar `document_chunks`.**
   - `PATCH /api/v1/documents/{job_id}/activate`: poner `job.is_active = True`, commit, devolver `DocumentLifecycleResponse`. **No re-encolar ni reprocesar.**
   - `DELETE /api/v1/documents/{job_id}`: contar chunks asociados, eliminar `job` (PostgreSQL borra `document_chunks` vía `ON DELETE CASCADE`), borrar archivo físico `job.storage_path` y `storage/extracted/{job_id}.txt` si existen, devolver `DocumentDeleteResponse`.
2. **Búsqueda vectorial en `app/api/v1/search.py`**:
   - En `POST /api/v1/search`:
     - Obtener `query_vec = embedding_service.embed_query(payload.query, payload.model)`.
     - Seleccionar columna dinámica desde `MODEL_SPECS[payload.model].column_name` (`emb_u2t02`, `emb_symmetric`, o `emb_e5`).
     - Hacer `JOIN` de `DocumentChunk` con `DocumentJob` filtrando estrictamente `DocumentJob.is_active.is_(True)` y `DocumentJob.status == JobStatus.COMPLETED` y `vector_col.is_not(None)`.
     - Ordenar por `vector_col.cosine_distance(query_vec).asc()`, limitar a `payload.top_k`, y calcular `similarity_score = round(1.0 - float(distance), 4)`.
   - Exportar una función auxiliar `execute_vector_search(db, query, model, top_k)` para que Rivaldo la reutilice directo en su agente si lo desea.
3. **Interfaz Web (`app/static/*`)**:
   - Mostrar cada documento con su estado (`PENDING`/`PROCESSING`/`COMPLETED`/`FAILED`), progreso, `chunk_count` y badge `Activo`/`Inactivo`.
   - Botones funcionales por fila: **Desactivar / Reactivar** y **Eliminar** (con confirmación).
   - Sección de **Búsqueda Semántica**: input de query, selector de los 3 modelos (consumiendo `GET /api/v1/models`), `top_k`, y tarjetas con documento fuente, `chunk_index`, texto y `similarity_score`.
   - Sección simple para **Agente RAG**: input de pregunta que llama a `POST /api/v1/agent/ask` y muestra respuesta + citas + traza de tool calls.
4. **Tests y Reporte**:
   - `tests/test_lifecycle_and_search.py`: verificar semántica (desactivado no sale, reactivado vuelve sin reprocesar, eliminado borra chunks).
   - Redactar en `docs/part1_2_design.md`: párrafo de defensa del chunking (Parte 1) y diseño del esquema `pgvector` + justificación de almacenamiento en bytes por dimensión (Parte 2).

### Prompt sugerido para tu agente de IA
> "Lee `AGENTS.md` y la sección de Bianca en `docs/TEAM_TASKS.md`. Implementa los endpoints de ciclo de vida en `app/api/v1/documents.py`, el endpoint de búsqueda vectorial en `app/api/v1/search.py`, actualiza la UI en `app/static/` y agrega tests en `tests/test_lifecycle_and_search.py`. Al terminar, verifica con `ruff check app tests` y `pytest`."

---

## 2. Rivaldo — Agente RAG con Tool Calling y Comparativa (Parte 7)
- **Rama**: `feature/rivaldo-rag-agent`
- **Archivos**: `app/services/agent.py`, `app/api/v1/agent.py`, `tests/test_agent_loop.py`, `docs/part7_agent_comparison.md`

### Tareas concretas
1. **Servicio del Agente (`app/services/agent.py`)**:
   - Usar `openai.OpenAI(api_key=settings.LLM_API_KEY, base_url=settings.LLM_BASE_URL)`.
   - Definir herramienta OpenAI `search_corpus` con parámetros `{ "query": string, "top_k": integer }`.
   - Implementar el **tool-calling loop**:
     - Enviar `system_prompt` + pregunta del usuario.
     - Mientras el LLM devuelva `tool_calls` y `step < settings.AGENT_MAX_TOOL_CALLS`: ejecutar la búsqueda vectorial (vía `execute_vector_search` o `POST /api/v1/search` con el modelo configurado en `settings.AGENT_DEFAULT_SEARCH_MODEL`), devolver al LLM los chunks con `[filename | chunk_index | score | content]`, y registrar cada paso en `AgentToolCallTrace`.
     - Al obtener la respuesta final en lenguaje natural, extraer/devolver `citations` (`AgentCitation`).
   - En el `system_prompt`, exigir que **cada afirmación basada en el corpus cite documento y chunk** (ej. `[archivo.pdf, chunk #3]`), y que si el corpus no tiene respuesta, lo diga explícitamente.
2. **Endpoint (`app/api/v1/agent.py`)**:
   - Conectar `POST /api/v1/agent/ask` con `app/services/agent.py` respetando `AgentAskRequest` y `AgentAskResponse`.
   - Manejar error claro (`503` o `400`) si `LLM_API_KEY` no está configurada en `.env`.
3. **Tests (`tests/test_agent_loop.py`)**:
   - Probar el tool-calling loop con cliente OpenAI mockeado (caso 1: responde sin llamar tool; caso 2: llama tool 1–2 veces y cita fuentes; caso 3: respeta `AGENT_MAX_TOOL_CALLS`).
4. **Comparativa Directo vs. Agente (`docs/part7_agent_comparison.md`)**:
   - Declarar: `LLM_MODEL`, `AGENT_TEMPERATURE`, `AGENT_MAX_TOOL_CALLS`, `AGENT_TOP_K` y el `system_prompt` exacto.
   - Ejecutar **≥5 queries** reales comparando los resultados crudos de `/api/v1/search` vs. la respuesta del agente, explicando dónde el agente agregó valor y dónde la búsqueda directa era suficiente.

### Prompt sugerido para tu agente de IA
> "Lee `AGENTS.md` y la sección de Rivaldo en `docs/TEAM_TASKS.md`. Implementa el agente RAG con tool-calling loop en `app/services/agent.py`, conéctalo en `app/api/v1/agent.py` respetando `app/schemas/agent.py`, y escribe tests con mocks en `tests/test_agent_loop.py`. No hardcodees API keys; usa `app.config.settings`."

---

## 3. Damian — Benchmark de Recuperación, E5 Erróneo y Análisis SQL (Partes 4, 5 y 6)
- **Rama**: `feature/damian-benchmark-sql`
- **Archivos**: `scripts/run_benchmark.py`, `scripts/sql_analysis.sql`, `benchmark/results/*`, `docs/part6_analysis.md`

### Tareas concretas
1. **Script reproducible de benchmark (`scripts/run_benchmark.py`)**:
   - Leer `benchmark/labeled_queries.json` (mientras Jona finaliza las ≥20 queries, probar con un archivo de ejemplo de 3 queries).
   - Evaluar sobre los mismos chunks activos de `pgvector` **4+ configuraciones**:
     1. `u2t02` (`RusselKuAguilar/simcse-bert-uncased-unsup`)
     2. `symmetric` (`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`)
     3. `e5_correct` (`intfloat/multilingual-e5-base`, `E5Mode.CORRECT`: `passage:` / `query:`)
     4. `e5_wrong_no_prefix` (`E5Mode.NO_PREFIX`) y/o `e5_wrong_swapped` (`E5Mode.SWAPPED`) — re-embebiendo chunks y queries en memoria dentro del script sin alterar `pgvector`.
   - Calcular métricas (`Recall@5`, `MRR@10`, `nDCG@5`) y generar una **única tabla comparativa** en Markdown y CSV (`benchmark/results/benchmark_table.md`).
2. **Análisis SQL y `pgvector` (`scripts/sql_analysis.sql`)**:
   - Conteo total de vectores almacenados (`COUNT(*) * 3` o por columna).
   - Tamaño de tabla e índices (`pg_size_pretty(pg_total_relation_size('document_chunks'))`, `pg_relation_size`, `pg_indexes_size`).
   - `EXPLAIN (ANALYZE, BUFFERS)` de una query exacta normal vs. la misma query con filtro `JOIN document_jobs ... WHERE is_active = TRUE`.
   - Medición del costo (tiempo y operaciones SQL) de cada operación de ciclo de vida (`ingest`, `deactivate`, `reactivate`, `delete`).
3. **Análisis Parte 6 (`docs/part6_analysis.md`)**:
   - Responder cada viñeta de Parte 6 de `U3T01.pdf`: ganador global y por tipo de query (cortas/largas, idioma), impacto de E5 erróneo por query, por qué `simcse-bert-uncased-unsup` pierde (SNLI 100k, inglés, 64 tokens, dominio) y qué cambiaría al reentrenarlo, métricas de almacenamiento/`EXPLAIN`, y **≥2 casos de fallo** detallados.

### Prompt sugerido para tu agente de IA
> "Lee `AGENTS.md` y la sección de Damian en `docs/TEAM_TASKS.md`. Crea `scripts/run_benchmark.py` usando `app.services.embedder` (`E5Mode.CORRECT`, `E5Mode.NO_PREFIX`, `E5Mode.SWAPPED`) para evaluar los 3 modelos + E5 erróneo y generar la tabla única de Recall@k, MRR y nDCG. Crea también `scripts/sql_analysis.sql` con las consultas de tamaño de tabla y `EXPLAIN (ANALYZE, BUFFERS)` normal vs active-only."

---

## 4. Jona — Set Etiquetado (≥20 Queries), QA Manual, Evidencias y Reporte Final
- **Rama**: `feature/jona-queries-qa-report`
- **Archivos**: `benchmark/labeled_queries.json`, `benchmark/JUDGING_PROTOCOL.md`, `docs/REPORT.md`, `docs/QA_EVIDENCE.md`

### Tareas concretas
1. **Conjunto Etiquetado (≥20 Queries) y Protocolo (`benchmark/labeled_queries.json` y `benchmark/JUDGING_PROTOCOL.md`)**:
   - Definir junto al equipo el corpus de prueba (10–25 documentos) e ingestarlo en el sistema.
   - Escribir **≥20 queries realistas** en el idioma del corpus (incluyendo queries cortas, largas y paráfrasis).
   - Formato recomendado de `benchmark/labeled_queries.json`:
     ```json
     [
       {
         "query_id": "q01",
         "query": "¿Cómo maneja el sistema los documentos desactivados?",
         "type": "short",
         "language": "es",
         "relevant_chunks": [
           {"filename": "U3T01.pdf", "chunk_index": 2, "grade": 2}
         ]
       }
     ]
     ```
   - Documentar en `benchmark/JUDGING_PROTOCOL.md`: quién evaluó, cuántos chunks vio cada evaluador y cómo se resolvieron desacuerdos.
2. **QA Manual End-to-End y Evidencias (`docs/QA_EVIDENCE.md`)**:
   - Levantar el proyecto desde cero (`docker compose up --build -d`) y validar los 5 puntos de Parte 3 y Parte 7.
   - Tomar capturas limpias de UI, estados, búsquedas por modelo, respuestas del agente con citas y salidas de `EXPLAIN`.
3. **Ensamblaje del Reporte Final (`docs/REPORT.md` -> exportar a PDF)**:
   - Unir `docs/part1_2_design.md` (Bianca), `benchmark/JUDGING_PROTOCOL.md` (Jona), `benchmark/results/benchmark_table.md` + `docs/part6_analysis.md` (Damian), y `docs/part7_agent_comparison.md` (Rivaldo).
   - **Obligatorio**: incluir los **nombres completos de los 5 integrantes** en la portada del reporte y verificar que no haya ninguna API key en el reporte ni en el repo.
