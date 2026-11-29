# Parte 7: Agente RAG con Tool Calling y Comparativa Directo vs. Agente

**Módulo:** `feature/rivaldo-rag-agent`  
**Responsable:** Rivaldo  
**Archivos implementados:** `app/services/agent.py`, `app/api/v1/agent.py`, `tests/test_agent_loop.py`, `docs/part7_agent_comparison.md`

---

## 1. Declaración del Agente y Configuración Fija

El sistema RAG expone el endpoint `POST /api/v1/agent/ask`, implementado mediante un *tool-calling loop* sobre una API compatible con OpenAI (`openai.OpenAI`). La clave `LLM_API_KEY` se carga exclusivamente desde el archivo local `.env` mediante `app.config.settings` y nunca se incluye en el repositorio ni en este reporte.

| Parámetro | Valor fijado | Descripción |
| :--- | :--- | :--- |
| **Proveedor OpenAI-compatible** | Groq (`https://api.groq.com/openai/v1`) | API compatible con OpenAI con soporte nativo de *tool calling*. |
| **`LLM_MODEL`** | `openai/gpt-oss-120b` | Modelo de lenguaje encargado de decidir búsquedas y sintetizar respuestas con citas. |
| **`AGENT_TEMPERATURE`** | `0.2` | Temperatura baja para maximizar fidelidad factual y consistencia en citas. |
| **`AGENT_MAX_TOOL_CALLS`** | `4` | Presupuesto máximo de invocaciones a herramientas por pregunta (al agotarse, se fuerza respuesta final con `tool_choice="none"`). |
| **`AGENT_TOP_K`** | `5` | Número máximo de chunks recuperados por cada invocación de `search_corpus`. |
| **`AGENT_DEFAULT_SEARCH_MODEL`** | `e5` (`intfloat/multilingual-e5-base`) | Modelo vectorial por defecto (asimétrico: `"passage: "` al indexar chunks y `"query: "` al consultar), filtrando estrictamente documentos con `is_active = TRUE` y `status = COMPLETED`. |
| **Herramienta expuesta** | `search_corpus(query: string, top_k?: integer)` | Ejecuta búsqueda vectorial por similitud coseno y devuelve cada chunk con `[filename | chunk #index | score | content]`. |

### System Prompt exacto (`AGENT_SYSTEM_PROMPT` en `app/services/agent.py`)

```text
You are a precise, evidence-grounded RAG assistant for a document vector search system. You have access to a tool called `search_corpus` that searches the active document collection by semantic similarity.

Rules:
1. Decide whether you need to search the corpus before answering. For questions about the documents, facts, specifications, requirements, or details in the collection, call `search_corpus` with a focused query. You may refine and call the tool again if the first search does not retrieve enough evidence.
2. For simple greetings or meta-questions that do not require document facts, you may answer directly without calling any tool.
3. Ground every factual claim from the corpus strictly in the retrieved chunks. Never invent facts, numbers, filenames, or chunk indices.
4. Citation requirement: Every claim based on the corpus MUST explicitly cite its source document and chunk index using the exact format `[filename, chunk #<index>]` (for example: `[U3T01.pdf, chunk #2]`).
5. If the retrieved chunks do not contain enough evidence to answer the question, state clearly that the active corpus does not contain sufficient information to answer it.
6. Reply in the same language as the user's question.
```

---

## 2. Metodología de Comparación

Para contrastar la búsqueda vectorial directa (`top_k = 5`, modelo `intfloat/multilingual-e5-base` en modo `E5Mode.CORRECT`) frente al agente RAG (`openai/gpt-oss-120b`, `temperature = 0.2`), se indexaron los documentos base del proyecto (`U3T01.pdf`, `AGENTS.md`, `docs/TEAM_TASKS.md`, `README.md`, `CONTRIBUTING.md`; **24 chunks** generados con la configuración declarada de `200` palabras y `40` de traslape) y se ejecutaron **6 queries** que cubren:

- Lookups puntuales de un solo dato (Q1, Q4),
- Explicación de reglas técnicas dentro de un chunk denso (Q3),
- Síntesis multi-chunk / multi-documento (Q2, Q5),
- Pregunta fuera del corpus para evaluar detección de ausencia de evidencia (Q6).

*(Nota: Al integrarse el corpus definitivo de 10–25 documentos del equipo en `dev`, este mismo flujo es reproducible directamente contra `POST /api/v1/search` y `POST /api/v1/agent/ask`.)*

---

## 3. Resumen Comparativo (6 Queries)

| ID | Tipo de consulta | Top-1 búsqueda directa (score) | Tool calls del agente | Citas del agente | Veredicto |
| :--- | :--- | :--- | :---: | :--- | :--- |
| **Q1** | Lookup puntual de configuración | `AGENTS.md` #0 (`0.8314`) | 2 | `AGENTS.md #1`, `U3T01.pdf #1` | **Búsqueda directa suficiente** |
| **Q2** | Síntesis multi-documento (reglas + asignación) | `U3T01.pdf` #2 (`0.8420`) | 2 | `docs/TEAM_TASKS.md #0`, `AGENTS.md #2` | **Agente aporta alto valor** |
| **Q3** | Restricciones técnicas de dependencias | `AGENTS.md` #1 (`0.8815`) | 1 | `AGENTS.md #1` | **Agente aporta valor moderado** |
| **Q4** | Dato concreto de infraestructura | `AGENTS.md` #0 (`0.8227`) | 1 | `U3T01.pdf #7` | **Búsqueda directa suficiente** |
| **Q5** | Síntesis multi-chunk (modelos, dims y E5) | `U3T01.pdf` #3 (`0.8480`) | 1 | `U3T01.pdf #3`, `AGENTS.md #0`, `AGENTS.md #1` | **Agente aporta alto valor** |
| **Q6** | Pregunta fuera del corpus (negativa) | `docs/TEAM_TASKS.md` #5 (`0.8081`) | 3 | `[]` (abstención correcta) | **Agente aporta valor crítico** |

---

## 4. Comparativa Detallada por Query

### Q1 — Lookup puntual de configuración
> **Query:** *¿Cuál es la configuración de chunking declarada en el proyecto (tamaño de ventana y traslape)?*

- **Búsqueda directa (top-5 E5):**
  1. `AGENTS.md`, chunk `#0` (`score = 0.8314`) — contiene literalmente: *`Chunking (app/services/chunker.py): una sola estrategia declarada (200 palabras, overlap 40 palabras)`*.
  2. `docs/TEAM_TASKS.md`, chunk `#6` (`score = 0.8289`).
  3. `docs/TEAM_TASKS.md`, chunk `#2` (`score = 0.8259`).
  4. `docs/TEAM_TASKS.md`, chunk `#5` (`score = 0.8218`).
  5. `AGENTS.md`, chunk `#2` (`score = 0.8174`).
- **Traza de *tool calls* del agente (2 pasos):**
  - Paso 1: `search_corpus(query="configuración de chunking tamaño de ventana traslape proyecto", top_k=5)` → 5 chunks.
  - Paso 2: `search_corpus(query="200 palabras overlap 40 palabras chunking app/services/chunker.py", top_k=5)` → 5 chunks.
- **Respuesta del agente:**
  > La estrategia de **chunking** declarada en el proyecto es una única configuración fija: cada ventana contiene **200 palabras** y se solapa **40 palabras** con la ventana anterior. Esta configuración está especificada en el código del servicio de chunking (`app/services/chunker.py`) y se menciona en la documentación del proyecto `[AGENTS.md, chunk #1]` y en la descripción del proyecto en el PDF `[U3T01.pdf, chunk #1]`.
- **Análisis (Directa vs. Agente):** **La búsqueda directa era suficiente.** El dato exacto (`200` palabras, `40` de overlap) aparece ya en el resultado #1 de la búsqueda vectorial sin necesidad de latencia adicional ni 2 llamadas al LLM. De hecho, en el paso 2 el agente refinó la búsqueda y citó el chunk siguiente donde se repite el traslape (`AGENTS.md #1`), demostrando que en lookups de un solo parámetro el costo extra del agente no se justifica.

---

### Q2 — Síntesis multi-documento (semántica + asignación de equipo)
> **Query:** *Compara la semántica de desactivar, reactivar y eliminar documentos en U3T01 y explica qué integrante del equipo implementa esos endpoints y en qué archivo.*

- **Búsqueda directa (top-5 E5):**
  1. `U3T01.pdf`, chunk `#2` (`score = 0.8420`) — semántica de negocio en inglés (`deactivate`, `reactivate`, `delete`).
  2. `docs/TEAM_TASKS.md`, chunk `#1` (`score = 0.8397`) — búsqueda vectorial e interfaz.
  3. `docs/TEAM_TASKS.md`, chunk `#0` (`score = 0.8370`) — asignación a Bianca y detalle de endpoints en `app/api/v1/documents.py`.
  4. `CONTRIBUTING.md`, chunk `#0` (`score = 0.8360`) — resumen de ramas y propiedad de archivos.
  5. `AGENTS.md`, chunk `#0` (`score = 0.8315`) — esquema general de BD.
- **Traza de *tool calls* del agente (2 pasos):**
  - Paso 1: `search_corpus(query="U3T01 desactivar reactivar eliminar documentos endpoint integrante equipo archivo", top_k=5)` → 5 chunks.
  - Paso 2: `search_corpus(query="AGENTS.md reactivar eliminar documento is_active", top_k=5)` → 5 chunks.
- **Respuesta del agente:**
  > Sintetizó una tabla comparativa con los tres endpoints (`PATCH /api/v1/documents/{job_id}/deactivate`, `PATCH /api/v1/documents/{job_id}/activate` y `DELETE /api/v1/documents/{job_id}`), detallando el cambio sobre `job.is_active`, la preservación de `document_chunks` al desactivar, la reactivación sin reprocesamiento y el borrado en cascada (`ON DELETE CASCADE`) junto con los archivos físicos (`[TEAM_TASKS.md, chunk #0]`, `[AGENTS.md, chunk #2]`), además de señalar explícitamente que **Bianca** los implementa en `app/api/v1/documents.py` (`[TEAM_TASKS.md, chunk #0]`).
- **Análisis (Directa vs. Agente):** **El agente aportó un valor claro.** La respuesta completa estaba repartida entre varios documentos (`U3T01.pdf`, `docs/TEAM_TASKS.md` y `AGENTS.md`). Mientras que la búsqueda directa obliga al usuario a leer múltiples fragmentos largos y cruzarlos manualmente, el agente hizo una segunda consulta dirigida a `AGENTS.md` para confirmar la regla de `is_active` y devolvió una tabla unificada con trazabilidad por chunk.

---

### Q3 — Explicación de restricciones técnicas de dependencias
> **Query:** *¿Por qué no se debe bajar la versión de sentence-transformers ni quitar kombu en requirements.txt?*

- **Búsqueda directa (top-5 E5):**
  1. `AGENTS.md`, chunk `#1` (`score = 0.8815`) — contiene ambas reglas dentro de una lista extensa con embeddings, seguridad y semántica.
  2. `AGENTS.md`, chunk `#2` (`score = 0.8479`).
  3. `docs/TEAM_TASKS.md`, chunk `#7` (`score = 0.8423`).
  4. `docs/TEAM_TASKS.md`, chunk `#5` (`score = 0.8417`).
  5. `AGENTS.md`, chunk `#3` (`score = 0.8391`).
- **Traza de *tool calls* del agente (1 paso):**
  - Paso 1: `search_corpus(query="bajar la versión de sentence-transformers quitar kombu requirements.txt por qué no se debe", top_k=5)` → 5 chunks.
- **Respuesta del agente:**
  > Explicó de forma separada ambas causas: (1) `RusselKuAguilar/simcse-bert-uncased-unsup` fue exportado con `sentence-transformers==6.1.0` y falla en versiones 3.x/4.x (`[AGENTS.md, chunk #1]`); y (2) mientras `redis==5.2.1` esté activo, Celery 5.4 con un Kombu más nuevo exige `redis>=6.1.0`, rompiendo `worker` y `flower`, por lo que se mantiene `kombu==5.4.2` (`[AGENTS.md, chunk #1]`).
- **Análisis (Directa vs. Agente):** **Aporte moderado del agente.** La búsqueda directa ya recuperó el chunk correcto en el primer lugar con la similitud más alta del experimento (`0.8815`). El valor añadido del agente aquí es de **compresión y claridad**: extrajo únicamente las dos causas técnicas relevantes de un fragmento de 200 palabras mezclado con otras secciones, sin ruido.

---

### Q4 — Dato concreto de infraestructura
> **Query:** *¿Qué imagen de Docker y extensión SQL se usan para la base de datos vectorial?*

- **Búsqueda directa (top-5 E5):**
  1. `AGENTS.md`, chunk `#0` (`score = 0.8227`) — incluye `pgvector/pgvector:pg16` y mención a la extensión `vector`.
  2. `docs/TEAM_TASKS.md`, chunk `#5` (`score = 0.8155`).
  3. `AGENTS.md`, chunk `#2` (`score = 0.8132`).
  4. `U3T01.pdf`, chunk `#7` (`score = 0.8110`) — incluye el comando exacto `CREATE EXTENSION vector`.
  5. `docs/TEAM_TASKS.md`, chunk `#6` (`score = 0.8106`).
- **Traza de *tool calls* del agente (1 paso):**
  - Paso 1: `search_corpus(query="Docker image vector database SQL extension", top_k=5)` → 5 chunks.
- **Respuesta del agente:**
  > La base de datos vectorial se despliega con la imagen Docker **`pgvector/pgvector:pg16`** y, dentro de PostgreSQL, se habilita la extensión SQL mediante el comando **`CREATE EXTENSION vector`** — la extensión se llama **`vector`** `[U3T01.pdf, chunk #7]`.
- **Análisis (Directa vs. Agente):** **La búsqueda directa era suficiente** para responder el hecho puntual, ya que `AGENTS.md #0` salía en el primer puesto y `U3T01.pdf #7` en el cuarto. Sin embargo, destaca un comportamiento interesante del agente: **tradujo automáticamente la query al inglés** (`"Docker image vector database SQL extension"`) para alinear mejor la recuperación con las notas en inglés de `U3T01.pdf`, obteniendo la sentencia SQL exacta `CREATE EXTENSION vector`.

---

### Q5 — Síntesis multi-chunk (3 modelos, dimensiones y configuraciones erróneas de E5)
> **Query:** *¿Cuáles son los tres modelos de embeddings del pipeline, sus dimensiones en pgvector y qué configuraciones erróneas deben evaluarse para E5 en el benchmark?*

- **Búsqueda directa (top-5 E5):**
  1. `U3T01.pdf`, chunk `#3` (`score = 0.8480`) — describe los 3 modelos y las configuraciones erróneas de E5 (`no prefixes` / `prefixes swapped`), pero **no incluye** las dimensiones ni los nombres de columnas en `pgvector`.
  2. `docs/TEAM_TASKS.md`, chunk `#5` (`score = 0.8373`).
  3. `docs/TEAM_TASKS.md`, chunk `#4` (`score = 0.8370`) — menciona `E5Mode.NO_PREFIX` y `E5Mode.SWAPPED`, pero sin dimensiones.
  4. `AGENTS.md`, chunk `#1` (`score = 0.8344`) — lista los 3 modelos con sus dimensiones (`768d`, `384d`, `768d`) y `E5Mode`.
  5. `AGENTS.md`, chunk `#0` (`score = 0.8325`) — define los nombres exactos de columna (`emb_u2t02`, `emb_symmetric`, `emb_e5`).
- **Traza de *tool calls* del agente (1 paso):**
  - Paso 1: `search_corpus(query="tres modelos de embeddings del pipeline dimensiones pgvector configuraciones erróneas E5 benchmark", top_k=5)` → 5 chunks.
- **Respuesta del agente:**
  > Construyó una tabla consolidando identificador, repositorio de Hugging Face, dimensionalidad y columna `pgvector` (`u2t02` / `768d` / `emb_u2t02`, `symmetric` / `384d` / `emb_symmetric`, `e5` / `768d` / `emb_e5`) y listó ambas configuraciones erróneas de E5 (**sin prefijos** → `E5Mode.NO_PREFIX` y **prefijos intercambiados** → `E5Mode.SWAPPED`), citando de forma diferenciada `[U3T01.pdf, chunk #3]`, `[AGENTS.md, chunk #0]` y `[AGENTS.md, chunk #1]`.
- **Análisis (Directa vs. Agente):** **El agente aportó un valor sustancial.** Ningún chunk individual contenía los tres sub-elementos de la pregunta completos; el agente integró evidencia de **3 chunks en 2 documentos distintos** en una sola tabla legible y verificable.

---

### Q6 — Pregunta fuera del corpus (detección de ausencia de evidencia)
> **Query:** *¿Cuántos expedientes clínicos de cardiología incluye el corpus y qué costo por millón de tokens tiene GPT-5?*

- **Búsqueda directa (top-5 E5):**
  1. `docs/TEAM_TASKS.md`, chunk `#5` (`score = 0.8081`) — habla de benchmark SQL (irrelevante).
  2. `docs/TEAM_TASKS.md`, chunk `#6` (`score = 0.7983`) — habla del set etiquetado de Jona (irrelevante).
  3. `AGENTS.md`, chunk `#1` (`score = 0.7980`) — habla de dependencias y embeddings (irrelevante).
  4. `AGENTS.md`, chunk `#0` (`score = 0.7950`) — habla de arquitectura base (irrelevante).
  5. `AGENTS.md`, chunk `#2` (`score = 0.7922`) — habla de CI y ciclo de vida (irrelevante).
- **Traza de *tool calls* del agente (3 pasos):**
  - Paso 1: `search_corpus(query="expedientes clínicos de cardiología número de expedientes", top_k=5)` → 5 chunks.
  - Paso 2: `search_corpus(query="expedientes clínicos de cardiología", top_k=5)` → 5 chunks.
  - Paso 3: `search_corpus(query="costo por millón de tokens GPT-5", top_k=5)` → 5 chunks.
- **Respuesta del agente:**
  > Lo siento, pero el corpus activo no contiene información sobre cuántos expedientes clínicos de cardiología incluye ni sobre el costo por millón de tokens de GPT-5. No hay evidencia suficiente en los documentos disponibles para responder a esas preguntas.
- **Análisis (Directa vs. Agente):** **El agente aportó un valor crítico.** Un rasgo bien conocido de `intfloat/multilingual-e5-base` es que sus similitudes coseno se concentran en una banda estrecha alta (~`0.78–0.88`), por lo que la búsqueda directa devolvió 5 resultados con puntajes engañosamente altos (`0.7922–0.8081`) aunque **ninguno respondía la pregunta**. El agente descompuso la consulta en sub-búsquedas independientes (3 *tool calls*), verificó la ausencia de soporte documental y se abstuvo explícitamente con `citations = []`, evitando tanto falsos positivos como alucinaciones.

---

## 5. Conclusiones y Lecciones de Ingeniería

1. **Cuándo basta la búsqueda directa (`POST /api/v1/search`):**
   - Consultas de un solo dato puntual que vive en un único chunk (Q1, Q4), donde el usuario solo necesita localizar el pasaje original con baja latencia (~milisegundos) y costo cero de inferencia LLM.
2. **Cuándo el agente RAG (`POST /api/v1/agent/ask`) agrega valor real:**
   - **Síntesis multi-chunk / multi-documento (Q2, Q5):** combina hechos dispersos en varios archivos en una respuesta estructurada y citada.
   - **Descomposición y reformulación de queries (Q2, Q4, Q6):** reescribe sub-consultas (incluso cambiando de idioma cuando el documento fuente está en inglés) para mejorar la recuperación.
   - **Verificación y abstención en queries fuera de dominio (Q6):** detecta cuando los chunks recuperados por similitud vectorial no responden realmente la pregunta, superando la limitación de los puntajes coseno estrechos de E5.
3. **Control de presupuesto y trazabilidad:**
   - Fijar `AGENT_MAX_TOOL_CALLS = 4` y limitar `top_k <= AGENT_TOP_K (5)` evita ciclos infinitos y controla el consumo de tokens por minuto (especialmente relevante en cuentas gratuitas de Groq con límite de 8,000 TPM).
   - Validar las citas extraídas contra el conjunto de chunks realmente recuperados en la sesión garantiza que `citations` contenga siempre `document_id`, `filename` y `chunk_index` auténticos sin citas inventadas.
