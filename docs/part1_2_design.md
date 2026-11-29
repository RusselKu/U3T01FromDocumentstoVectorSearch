# Partes 1 y 2: Chunking, Esquema `pgvector` y Ciclo de Vida

**Módulo:** `feature/bianca-lifecycle-ui`
**Responsable:** Bianca
**Archivos implementados:** `app/api/v1/documents.py` (ciclo de vida), `app/api/v1/search.py` (`POST /api/v1/search` + `execute_vector_search`), `app/static/*` (interfaz), `tests/test_lifecycle_and_search.py`, este documento.

---

## Parte 1 — Estrategia de chunking declarada

**Estrategia:** ventanas de palabras con traslape (*overlapping word windows*), **200 palabras por chunk y 40 palabras de traslape (20 %)**, implementada en `app/services/chunker.py` y fijada en `.env` (`CHUNK_SIZE_WORDS=200`, `CHUNK_OVERLAP_WORDS=40`). No se hizo barrido de parámetros: esta es la única configuración evaluada.

**Defensa.** El corpus mezcla PDFs, DOCX, TXT e imágenes con OCR, y el texto extraído de esos formatos no conserva de forma confiable párrafos ni límites de oración (saltos de línea a mitad de frase en PDF, ruido de OCR, tablas aplanadas). Partir por párrafos u oraciones haría depender la calidad del chunk de la calidad del parser; contar palabras es determinista y funciona igual para todos los formatos. 200 palabras son suficientes para que un chunk contenga una idea completa (una definición, un requisito, un paso de un procedimiento) y a la vez pequeñas para que el vector no promedie varios temas distintos, lo que diluiría la similitud. El traslape de 40 palabras evita que una respuesta que cae justo en la frontera entre dos ventanas quede partida y sin recuperar: cualquier fragmento de hasta 40 palabras aparece completo en al menos un chunk, a costa de ~25 % más de chunks (paso efectivo de 160 palabras). Además, cada chunk guarda `chunk_index`, `char_start` y `char_end`, así que las citas del agente (`[archivo, chunk #n]`) y los juicios de relevancia del benchmark apuntan a una posición exacta del documento.

**Costo conocido y aceptado.** Los tres modelos no ven lo mismo de un chunk de 200 palabras: E5 acepta hasta 512 tokens y lo procesa completo, pero `paraphrase-multilingual-MiniLM-L12-v2` trunca en 128 tokens y nuestro modelo U2T02 (`simcse-bert-uncased-unsup`) fue entrenado con 64 tokens, así que solo "lee" el inicio de cada chunk. Mantuvimos un solo tamaño para todos porque la Parte 4 pide comparar modelos **sobre los mismos chunks**; si cada modelo tuviera su propio chunking, el benchmark mediría el chunking y no el modelo. Este efecto se discute como posible causa de fallo en el análisis de la Parte 6.

---

## Parte 2 — Esquema del almacén vectorial

### Tablas

```
document_jobs  (registro de documentos y su ciclo de vida)
├── id                 VARCHAR(36)  PK (UUID del job, devuelto en el claim-check)
├── filename, file_format, file_size_bytes, storage_path
├── status             ENUM(PENDING, PROCESSING, COMPLETED, FAILED)   [índice]
├── is_active          BOOLEAN NOT NULL DEFAULT TRUE                   [índice]
├── progress_percent, status_message, chunk_count
├── extracted_text, extracted_metadata (JSON), error_message
└── created_at, started_at, completed_at, processing_duration_sec

document_chunks  (una fila por chunk, con los 3 embeddings)
├── id                 SERIAL PK
├── document_id        VARCHAR(36) FK → document_jobs.id ON DELETE CASCADE  [índice]
├── chunk_index        INT          UNIQUE (document_id, chunk_index)
├── content            TEXT
├── word_count, char_start, char_end
├── emb_u2t02          vector(768)   RusselKuAguilar/simcse-bert-uncased-unsup
├── emb_symmetric      vector(384)   paraphrase-multilingual-MiniLM-L12-v2
└── emb_e5             vector(768)   intfloat/multilingual-e5-base  ("passage: " al indexar)
```

Con esto, cada chunk guarda lo que pide la Parte 2: su texto (`content`), de qué documento y posición viene (`document_id`, `chunk_index`, `char_start/char_end`) y sus embeddings. El estado del ciclo de vida vive solo en el registro (`document_jobs.status` e `is_active`).

### Decisión: una columna `vector(d)` de dimensión fija por modelo, en la misma fila

Cada modelo tiene una dimensión distinta (768 / 384 / 768). Lo resolvimos con **tres columnas tipadas, cada una con su dimensión exacta**, en la misma fila del chunk. Razones:

1. **Integridad por dimensión en la base de datos.** `vector(384)` rechaza cualquier vector que no tenga exactamente 384 componentes. Si alguien guarda por error un embedding de E5 en la columna del modelo simétrico, PostgreSQL lo rechaza al insertar en vez de producir distancias sin sentido después.
2. **Indexable.** Los índices ANN de pgvector (HNSW / IVFFlat) requieren una columna de dimensión fija. Una columna genérica `vector` sin dimensión (o una tabla "larga" con columna `model`) no podría indexarse por modelo. Hoy la búsqueda es exacta (ver abajo), pero el esquema permite agregar un índice por columna sin migrar datos.
3. **Mismos chunks para los tres modelos.** Como los tres vectores comparten fila, comparten texto, `chunk_index` y `document_id`. Esto garantiza que el benchmark compare modelos sobre exactamente los mismos chunks y que los juicios de relevancia `(filename, chunk_index)` sirvan para los tres.
4. **Ciclo de vida atómico.** Desactivar, reactivar y eliminar operan una sola vez por documento y afectan a los tres modelos a la vez (un solo `ON DELETE CASCADE`, un solo filtro `is_active`).

**Alternativas descartadas.** (a) Una tabla por modelo: triplica texto y metadatos, y obliga a mantener tres cascadas sincronizadas. (b) Tabla larga `(chunk_id, model, embedding vector)` sin dimensión: pierde la validación de dimensión y la posibilidad de indexar. (c) `halfvec` (float16, 2 bytes por dimensión): reduciría el almacenamiento a la mitad, pero con este tamaño de corpus el ahorro no justifica perder precisión en el benchmark; queda como optimización si el corpus crece.

### Justificación del tipo en bytes por dimensión

`vector` de pgvector guarda cada componente como `float4` (**4 bytes por dimensión**) más una cabecera de 8 bytes:

| Columna | Dimensión | Bytes por vector (4·d + 8) |
| :--- | ---: | ---: |
| `emb_u2t02` | 768 | 3 080 |
| `emb_symmetric` | 384 | 1 544 |
| `emb_e5` | 768 | 3 080 |
| **Total por chunk** | 1 920 | **7 704 (~7.5 KB)** |

Los modelos producen `float32`, así que `vector` (float4) los guarda sin pérdida. Por cada 1 000 chunks los embeddings ocupan ~7.3 MB, más el texto (~1.2–1.5 KB por chunk de 200 palabras). Para un corpus de 10–25 documentos esto es pequeño. El tamaño real medido de tabla e índices (`pg_total_relation_size`, `pg_indexes_size`) está en el análisis SQL de la Parte 6.

### Búsqueda vectorial (`POST /api/v1/search`)

`execute_vector_search(db, query, model, top_k)` en `app/api/v1/search.py`:

1. Calcula el embedding de la consulta con el modelo elegido (`embedding_service.embed_query`; en E5 se usa el prefijo `"query: "`).
2. Elige la columna dinámicamente con `MODEL_SPECS[model].column_name`.
3. Hace `JOIN` de `document_chunks` con `document_jobs` y filtra **`is_active = TRUE`**, **`status = COMPLETED`** y vector no nulo.
4. Ordena por distancia coseno (`<=>`), limita a `top_k` y devuelve `similarity_score = 1 − distancia` redondeado a 4 decimales.

Es búsqueda **exacta** (sin índice ANN): con este tamaño de corpus un escaneo secuencial tarda milisegundos y da el ranking exacto, que es lo que queremos medir en el benchmark (un índice aproximado agregaría error propio). La misma función la usa el agente RAG de la Parte 7 (`app/services/agent.py`), así que la búsqueda directa y el agente aplican exactamente la misma semántica de documentos activos.

### Semántica del ciclo de vida

| Operación | Endpoint | Qué hace en la BD | Qué **no** hace |
| :--- | :--- | :--- | :--- |
| Desactivar | `PATCH /api/v1/documents/{id}/deactivate` | `UPDATE document_jobs SET is_active = FALSE` (1 fila) | No toca `document_chunks` ni los embeddings |
| Reactivar | `PATCH /api/v1/documents/{id}/activate` | `UPDATE document_jobs SET is_active = TRUE` (1 fila) | No re-encola en Celery, no re-extrae, no re-embebe |
| Eliminar | `DELETE /api/v1/documents/{id}` | `DELETE FROM document_jobs` → PostgreSQL borra los chunks y sus 3 embeddings por `ON DELETE CASCADE`; luego se borran `storage/uploads/{id}.*` y `storage/extracted/{id}.txt` | — |

Como el filtro `is_active` está en el registro y no en los chunks, desactivar y reactivar cuestan lo mismo sin importar cuántos chunks tenga el documento. Desactivar y reactivar son idempotentes, y los tres endpoints devuelven `404` si el documento no existe.

### Verificación (`tests/test_lifecycle_and_search.py`)

14 pruebas contra PostgreSQL + pgvector real (con vectores sintéticos deterministas, sin descargar modelos), cada una dentro de una transacción que se revierte al final, así que no modifican los datos del equipo:

- el ranking por similitud coseno funciona con los 3 modelos y respeta `top_k`;
- solo aparecen documentos `COMPLETED`;
- **un documento desactivado no aparece** en ningún modelo y sus vectores quedan intactos;
- **un documento reactivado vuelve sin reprocesar**: mismas filas de chunk (mismos `id`), mismos vectores y ninguna tarea encolada;
- **eliminar borra** el job, los chunks, los embeddings y los dos archivos de `storage/`, y tolera archivos que ya no existan;
- 404 para documentos inexistentes, e idempotencia.

Para ejecutarlas: `docker compose exec -T api pytest -v tests/test_lifecycle_and_search.py`. Si no hay PostgreSQL disponible (por ejemplo, en el runner ligero de CI) el módulo se omite automáticamente.
