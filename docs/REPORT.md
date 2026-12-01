# U3T01: From Documents to Vector Search

**Reporte integrado del equipo**

Universidad Politécnica de Yucatán · Trends in Data Science

Fecha de integración: 30 de noviembre de 2026

Base de código y resultados: `a03219e86d2901cac729b7e6ce2b4bf18ba3d390`

| Integrante | Contribución en U3T01 |
| :--- | :--- |
| Bianca Alexandra Acosta Castellanos | Ciclo de vida, búsqueda, interfaz y diseño del almacén |
| Angel Rivaldo Canche Chuc | Agente RAG, tool calling, citas y comparación directa |
| Russel Emmanuel Ku Aguilar | Arquitectura, infraestructura, pipeline e integración |
| Damian Sanchez Novelo | Benchmark, E5 erróneo y análisis SQL |
| Jonathan Abisai Velasco Martin | Queries, protocolo, QA y compilación del reporte |

Los nombres se recuperaron de las portadas de los reportes U1T02 y U2T02 incluidos en el corpus. El reporte integra las aportaciones versionadas del equipo. Las cifras de recuperación y SQL son resultados archivados de esas aportaciones; las verificaciones ejecutadas durante esta integración se identifican por separado en `docs/QA_EVIDENCE.md`.

## Resumen

El sistema transforma documentos en una colección consultable por significado: FastAPI recibe el archivo, Celery extrae el texto y genera chunks, tres modelos producen embeddings y PostgreSQL con pgvector almacena texto, procedencia y vectores. La interfaz permite subir, consultar estados, desactivar, reactivar, eliminar y buscar. Un agente con tool calling reutiliza la búsqueda y devuelve respuestas con citas de documento y chunk.

El benchmark archivado contiene **12 documentos, 125 chunks, 375 vectores y 24 queries** en inglés y español. E5 correcto obtiene el mejor Recall@5 (0.559028) y MRR@10 (0.581944). **E5 sin prefijos obtiene el mayor nDCG@5 (0.470912)**, por encima de E5 correcto (0.467180). Entre las tres configuraciones de producción, E5 correcto encabeza las tres métricas. Esta diferencia de 0.003732 en nDCG no demuestra una ventaja general de omitir prefijos: no se calcularon intervalos ni significación estadística.

La comparación del agente contiene seis preguntas sobre un corpus previo de cinco documentos y 24 chunks. Se presenta como experimento separado, sin atribuir sus resultados al corpus definitivo. El QA identifica además límites del etiquetado por pool y verificaciones pendientes; la presencia de una sección en este reporte no equivale a una prueba end-to-end aprobada.

## 1. Chunking y corpus

Se declaró una única estrategia de ventanas de **200 palabras**, con **40 palabras de traslape** y paso de 160. No hubo barrido de parámetros. La implementación conserva `chunk_index`, `char_start`, `char_end`, texto y número de palabras. Las ventanas funcionan sobre texto extraído cuya estructura de párrafos puede deteriorarse al procesar PDF u OCR. El traslape conserva contexto alrededor de los cortes; no garantiza que una pregunta compuesta quede contestada en un solo chunk.

La misma segmentación se usa para todos los modelos. Esto controla el corpus comparado, aunque sus tokenizadores y límites de entrada difieren. La documentación del proyecto declara límites de 64 tokens para U2T02, 128 para MiniLM y 512 para E5. Doscientas palabras no equivalen a un número fijo de tokens: no se puede garantizar que E5 siempre vea el chunk completo sin medir tokenización y truncamiento. El texto situado después del límite de un modelo puede afectar la recuperación.

El pipeline soporta más formatos; **este benchmark concreto contiene cuatro PDF y ocho TXT**, no imágenes ni DOCX. El balance controlado es el de las queries (12 EN / 12 ES). La antigua descripción de seis documentos por idioma no concuerda con el manifiesto y no se utiliza como conclusión experimental.

| Archivo del corpus | Chunks |
| :--- | ---: |
| U1T02.pdf | 3 |
| U1T02_Document_Intelligence_Report.pdf | 21 |
| U1T02_Pipeline_README.txt | 7 |
| U2T02_CPU_QA_Checklist.txt | 5 |
| U2T02_Model_Card_Unsup.txt | 5 |
| U2T02_SimCSE_Final_Report.pdf | 33 |
| U2T02_SimCSE_README.txt | 6 |
| U2T02_Supervised_Results_Jonav.txt | 8 |
| U3T01.pdf | 8 |
| U3T01_AGENTS_Guide.txt | 4 |
| U3T01_Part1_2_Design.txt | 9 |
| U3T01_Part7_Agent_Comparison.txt | 16 |
| **Total** | **125** |

Las etiquetas se refieren al catálogo congelado `benchmark/corpus_chunks.json`. No debe añadirse este reporte al corpus evaluado: contendría preguntas, respuestas y resultados de la propia evaluación.

## 2. Almacén vectorial y pipeline asíncrono

La subida persiste el archivo en almacenamiento compartido, crea un `DocumentJob` y encola su identificador. Es el patrón Claim-Check: el broker coordina trabajo sin transportar el archivo completo. El worker actualiza el estado, extrae texto, segmenta, calcula los tres embeddings y persiste los chunks. La interfaz consulta estados `PENDING`, `PROCESSING`, `COMPLETED` o `FAILED`.

`document_jobs` conserva identidad, archivo, estado, bandera `is_active`, progreso, texto extraído, metadatos y tiempos. `document_chunks` contiene la FK al documento, índice y offsets, contenido y las columnas `emb_u2t02 vector(768)`, `emb_symmetric vector(384)` y `emb_e5 vector(768)`. La pareja `(document_id, chunk_index)` es única y la FK tiene `ON DELETE CASCADE`.

Tres columnas con dimensión fija validan la forma de cada embedding y permiten que las configuraciones compartan exactamente la misma fila y procedencia. Es una decisión simple para un catálogo fijo de tres modelos. Una tabla normalizada de embeddings por modelo también sería posible; no es una imposibilidad técnica, sino otra decisión de esquema y validación. Actualmente no hay índices vectoriales aproximados.

| Modelo / columna | Dimensiones | Bytes por vector: 4d + 8 |
| :--- | ---: | ---: |
| U2T02 / emb_u2t02 | 768 | 3,080 |
| MiniLM / emb_symmetric | 384 | 1,544 |
| E5 / emb_e5 | 768 | 3,080 |
| **Total por chunk** | **1,920** | **7,704** |

Se usa `vector` con componentes de cuatro bytes. Los 125 chunks representan 963,000 bytes teóricos de valores vectoriales con sus cabeceras. El tamaño físico incluye texto, filas, páginas, índices y TOAST; no debe confundirse con este cálculo. Se conservó la precisión utilizada por los modelos en lugar de introducir `halfvec` como otra variable del experimento.

## 3. Interfaz y ciclo de vida

La interfaz implementa los cinco requisitos: subida de documentos, historial con estado y progreso, desactivación/reactivación, eliminación con confirmación y búsqueda con selector de modelo. Cada resultado muestra documento, índice de chunk, contenido y similitud. Incluye una sección de preguntas al agente con respuesta, citas y traza de herramientas.

| Operación | Comportamiento esperado y comprobación |
| :--- | :--- |
| Desactivar | Cambia `is_active` a falso. Se excluye de búsquedas de los tres modelos; conserva chunks y embeddings. |
| Reactivar | Cambia `is_active` a verdadero. Vuelve a participar sin encolar trabajo; conserva IDs, vectores y marcas de procesamiento. |
| Eliminar | Borra el documento y sus chunks por cascada; elimina los archivos original y extraído. La operación en BD y la limpieza de archivos son pasos distintos. |
| Buscar | Filtra `is_active = TRUE`, `status = COMPLETED` y vector no nulo; ordena por distancia coseno ascendente y devuelve `1 - distancia`. |

La búsqueda es exacta y usa el operador `<=>`. La puntuación es similitud coseno, no una probabilidad ni una garantía de que el contenido responda la pregunta. Las pruebas automatizadas del ciclo de vida usan PostgreSQL real y embeddings sintéticos; verifican semántica del almacén, pero no sustituyen una ingesta con modelos reales ni la inspección manual de botones. La matriz de evidencia está en `docs/QA_EVIDENCE.md`.

## 4. Modelos y configuraciones

| Configuración | Modelo | Tratamiento de pasajes y consultas |
| :--- | :--- | :--- |
| u2t02 | RusselKuAguilar/simcse-bert-uncased-unsup | Simétrico; sin prefijos |
| symmetric | sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 | Simétrico; sin prefijos |
| e5_correct | intfloat/multilingual-e5-base | `passage: ` para chunks; `query: ` para preguntas |
| e5_wrong_no_prefix | El mismo E5 | Sin prefijos en ambos lados |
| e5_wrong_swapped | El mismo E5 | `query: ` para chunks; `passage: ` para preguntas |

El rol de E5 distingue una necesidad de información de un pasaje que puede satisfacerla. Las variantes erróneas re-embeben tanto pasajes como consultas en memoria dentro del benchmark; no sobrescriben las columnas de producción. En todos los casos se usan las mismas 24 preguntas y los mismos candidatos activos y COMPLETED.

El modelo U2T02 utilizado es el no supervisado publicado en el Hub. Los resultados STS-B del modelo supervisado de Jona aparecen como contenido del corpus; **ese checkpoint supervisado no es el encoder usado por `u2t02`** en este benchmark.

## 5. Queries, juicios y métricas

Se conserva el set humano de `benchmark/labeled_queries.json`: 24 preguntas, 12 cortas y 12 largas, 12 en inglés y 12 en español. Incluye consultas factuales, explicaciones, reformulaciones y preguntas compuestas. Los estratos de longitud son categorías originales de diseño, no intervalos calculados por tokenizer.

Russel Emmanuel Ku Aguilar y Jonathan Abisai Velasco Martin revisaron candidatos de forma independiente y resolvieron diferencias releyendo el chunk frente a la pregunta. Jonathan confirmó la revisión de ambos durante esta integración. El protocolo original declara aproximadamente 15-25 candidatos por pregunta y evaluador: unión de top-10 de los tres modelos, más búsqueda por documento/palabras. No hay hojas individuales ni un total exacto por persona en el repositorio; no se inventan conteos de desacuerdos ni coeficientes de acuerdo.

La escala es 2 para respuesta directa/completa, 1 para evidencia parcial o contexto útil y 0 para no relevante. El JSON guarda 57 pares positivos, distribuidos en 52 chunks distintos. Los no etiquetados reciben cero al calcular métricas, pero no necesariamente fueron juzgados como negativos por una persona. Los índices son base cero y la identidad estable de una etiqueta es `(filename, chunk_index)`.

Se usa **nDCG@5 como métrica principal** por el orden y la relevancia graduada en los cinco resultados visibles. Recall@5 mide cobertura de positivos y MRR@10 la posición del primer resultado relevante. Para nDCG, la ganancia es `2^grade - 1` y el descuento `log2(rank + 1)`. Se promedia por query, sin ponderar por número de etiquetas. Las preguntas sin positivos serían N/A y se excluirían; ninguna de las 24 está en ese caso.

### Tabla comparativa única

Fuente: `benchmark/results/benchmark_table.csv`, corrida archivada del equipo; se verificó consistencia de agregados con sus 120 filas por query, no se reconstruyeron rankings a partir del CSV.

| Configuración | Recall@5 | MRR@10 | nDCG@5 | Queries |
| :--- | ---: | ---: | ---: | ---: |
| u2t02 | 0.274306 | 0.370486 | 0.288033 | 24 |
| symmetric | 0.468750 | 0.538591 | 0.427614 | 24 |
| e5_correct | **0.559028** | **0.581944** | 0.467180 | 24 |
| e5_wrong_no_prefix | 0.545139 | 0.578175 | **0.470912** | 24 |
| e5_wrong_swapped | 0.493056 | 0.560813 | 0.424940 | 24 |

El protocolo completo, los hashes de inputs y las observaciones de re-adjudicación están en `benchmark/JUDGING_PROTOCOL.md`. No se cambiaron etiquetas después de observar qué modelo ganaba.

## 6. Análisis

### 6.1 Ganadores por tipo e idioma

| Segmento: 12 queries cada uno | U2T02 nDCG@5 | MiniLM nDCG@5 | E5 correcto nDCG@5 | Lectura |
| :--- | ---: | ---: | ---: | :--- |
| Cortas | 0.2310 | 0.4445 | 0.5039 | E5 gana Recall y nDCG; MiniLM gana MRR |
| Largas | 0.3451 | 0.4107 | 0.4305 | E5 gana las tres métricas |
| Inglés | 0.3500 | 0.4106 | 0.3822 | MiniLM gana MRR y nDCG; E5 gana Recall |
| Español | 0.2261 | 0.4447 | 0.5522 | E5 gana las tres métricas |

Son comparaciones entre las tres configuraciones de producción. El ganador global depende de la métrica: entre las cinco filas, E5 sin prefijos gana nDCG y E5 correcto gana Recall/MRR. La hipótesis de que idioma, truncamiento y objetivo de entrenamiento contribuyen a las diferencias es plausible, pero este experimento no aísla cada causa.

### 6.2 Costo de usar E5 incorrectamente

Intercambiar prefijos reduce Recall@5 en 0.065972, MRR@10 en 0.021131 y nDCG@5 en 0.042240 frente al modo correcto. Omitirlos reduce Recall en 0.013889 y MRR en 0.003769, pero aumenta nDCG en 0.003732. Las diferencias son absolutas, no porcentajes relativos.

El efecto no es uniforme. En q02 el modo correcto encuentra el positivo en rango 2 (MRR 0.5) y swapped lo mueve al rango 6 (MRR 0.166667), fuera del top-5. En q06, Recall cae de 0.333333 a cero en ambas variantes erróneas. q08 y q14 conservan métricas perfectas en los tres modos E5. El desglose completo está en la tabla archivada; no se extrapola una penalización constante por omitir/intercambiar prefijos.

### 6.3 Modelo propio frente a preentrenados

U2T02 queda por debajo de MiniLM y E5. Su model card y reporte de entrenamiento describen BERT uncased, CLS, SNLI en inglés y longitud máxima de 64 tokens; el pool de entrenamiento no supervisado tiene 165,528 oraciones procedentes del subconjunto SNLI. Su objetivo de similitud entre oraciones cortas y el dominio de descripciones de imágenes difieren de recuperación de pasajes técnicos bilingües. Esto ayuda a interpretar su debilidad en preguntas españolas y respuestas situadas lejos del inicio del chunk, sin demostrar causalidad aislada.

Para reentrenar se propondría un encoder multilingüe, mayor límite de entrada y pares consulta-pasaje con negativos difíciles del dominio. La validación tendría que separar preguntas de desarrollo y prueba; no se debe entrenar ni seleccionar hiperparámetros sobre las mismas 24 queries y presentar después sus métricas como generalización.

### 6.4 Tamaño y consultas exactas

La salida SQL archivada registra PostgreSQL 16.16 y pgvector 0.8.7, 12 documentos activos y COMPLETED, 125 chunks y 375 vectores no nulos. `document_chunks` ocupa 180,224 bytes de heap, 49,152 bytes de índices y 1,335,296 bytes de relación total (incluye TOAST). Sus tres índices son B-tree; no hay HNSW ni IVFFlat.

| Consulta E5 con LIMIT 5 | Plan principal | Buffers compartidos hit | Planning ms | Execution ms |
| :--- | :--- | ---: | ---: | ---: |
| Sin filtro de ciclo de vida | Seq Scan + Nested Loop + top-N sort | 777 | 0.087 | 0.610 |
| Activos y COMPLETED | Seq Scan + Hash Join + top-N sort | 775 | 0.172 | 0.568 |

Ambas consultas usan el mismo vector almacenado como sonda. **No incluyen generar el embedding de una pregunta ni la latencia HTTP o del LLM.** Son mediciones puntuales con buffers calientes sobre un corpus pequeño; 0.568 frente a 0.610 ms no demuestra que filtrar acelere la consulta. El costo cambia con volumen, caché, concurrencia y distribución de documentos activos.

| Operación | Tiempo SQL archivado | Alcance real de la medida |
| :--- | ---: | :--- |
| Insertar job | 0.055 ms | Una fila sintética en transacción revertida |
| Insertar chunk | 0.201 ms | Una fila sintética y validación de FK |
| Desactivar | 0.074 ms | Actualización de bandera, sin borrar vectores |
| Reactivar | 0.032 ms | Actualización de bandera, sin re-embedding |
| Eliminar | 0.074 ms | Borrado de la prueba y su cascada; no es el costo de borrar cualquier documento |

Desactivar/reactivar actualiza un registro y no escala con los chunks del documento, aunque la búsqueda por PK, índices y locks tienen costo. Eliminar sí depende de las filas dependientes y de la limpieza de archivos. Los INSERT sintéticos no miden la ingesta completa; no se atribuye a ellos el tiempo de extracción o cálculo de embeddings.

### 6.5 Casos de fallo y límites del diagnóstico

**q23: propiedad de archivos y ramas.** El positivo `U3T01_AGENTS_Guide.txt`, chunk #3, contiene la tabla de asignaciones. Las cinco configuraciones registran cero en las tres métricas: ningún positivo aparece en top-10. La mezcla de rutas, nombres y formato tabular es una posible dificultad para embeddings de texto. El CSV no guarda rankings ni scores completos, por lo que no permite afirmar qué negativo desplazó al positivo.

**q03: score STS-B del modelo no supervisado.** La respuesta 67.32 está en `U2T02_Model_Card_Unsup.txt`, chunk #2. Las tres configuraciones de producción tienen Recall@5 cero; su primer positivo aparece en rango 7-10 según MRR. El corpus contiene muchas menciones de SimCSE, STS-B y scores del modelo supervisado, una posible confusión de entidades. Hay que revisar además la cobertura de etiquetas de las otras apariciones de la cifra.

**q10: limitaciones del model card.** Las cinco configuraciones tienen métricas cero con las etiquetas congeladas (#4 y #1). La inspección detectó que la limitación explícita de idioma/longitud está en #3, ausente de esos juicios. Este caso puede combinar recuperación deficiente y relevancias incompletas; no se usa como prueba concluyente de que ningún resultado respondiera. q04 y q24 también tienen evidencia relevante en chunks vecinos que se recomienda re-adjudicar.

El set fue juzgado mediante pooling, no exhaustivamente contra los 125 chunks para cada pregunta. El solapamiento y la repetición de respuestas entre reportes pueden producir falsos negativos de evaluación. Cualquier corrección requiere nueva versión de etiquetas y recalcular las cinco configuraciones; se preservan aquí las métricas de la versión realmente ejecutada.

## 7. Agente RAG

### 7.1 Configuración del experimento archivado

| Parámetro | Valor |
| :--- | :--- |
| Proveedor / base URL | Groq / https://api.groq.com/openai/v1 |
| Modelo de lenguaje | openai/gpt-oss-120b |
| Temperatura | 0.2 |
| Máximo de tool calls por pregunta | 4 |
| Resultados máximos por herramienta | 5 |
| Modelo de recuperación | e5, con prefijos correctos |
| Herramienta | search_corpus(query, top_k) |

Estos valores describen la comparación de Rivaldo. Los valores de ejemplo del repositorio (`gpt-4o-mini`, endpoint OpenAI) son distintos: reproducir ese experimento requiere configurar explícitamente el proveedor y modelo originales en el `.env` local, nunca incluir la clave en el reporte.

El loop envía la pregunta y las definiciones de herramientas al LLM; ejecuta las búsquedas solicitadas; devuelve chunks con procedencia y puntuación; registra cada llamada y solicita una respuesta final. Al agotar el presupuesto se impide llamar más herramientas. Las citas estructuradas se contrastan con chunks recuperados, pero la existencia de una cita no prueba que su texto sustente cada afirmación: hace falta revisión factual.

### 7.2 System prompt exacto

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

### 7.3 Búsqueda directa frente al agente: seis queries

Experimento heredado de `docs/part7_agent_comparison.md`: cinco documentos (`U3T01.pdf`, `AGENTS.md`, `docs/TEAM_TASKS.md`, `README.md`, `CONTRIBUTING.md`), 24 chunks, búsqueda E5 top-5. Los siguientes resultados son resúmenes del registro del equipo, no nuevas llamadas hechas durante la compilación. Los números de chunk pertenecen a aquel corpus; no se trasladan a archivos TXT renombrados del corpus definitivo.

**Q1. ¿Cuál es la configuración de chunking declarada en el proyecto (tamaño de ventana y traslape)?** La búsqueda coloca `AGENTS.md #0` primero, score 0.8314, con el dato 200/40. El agente usa dos herramientas y responde 200 palabras con 40 de traslape, citando `AGENTS.md #1` y `U3T01.pdf #1`. La búsqueda directa ya era suficiente. Antes de dar por aprobadas esas citas debe verificarse que los chunks citados, no solo el top-1, contienen los números.

**Q2. Compara la semántica de desactivar, reactivar y eliminar documentos en U3T01 y explica qué integrante del equipo implementa esos endpoints y en qué archivo.** Top-1: `U3T01.pdf #2`, 0.8420. En el top-5 también aparece `docs/TEAM_TASKS.md #0`. El agente hace dos búsquedas y sintetiza una tabla de operaciones, identifica a Bianca y `app/api/v1/documents.py`, citando TEAM_TASKS #0 y AGENTS #2. Su valor es reunir semántica y asignación dispersas; el usuario de la búsqueda debe cruzar varios pasajes.

**Q3. ¿Por qué no se debe bajar la versión de sentence-transformers ni quitar kombu en requirements.txt?** Top-1: `AGENTS.md #1`, 0.8815. El agente hace una llamada, explica compatibilidad del modelo y de Celery/Kombu/Redis, y cita el mismo chunk. El aporte es ordenar y condensar las dos razones; la recuperación directa ya localiza la evidencia principal.

**Q4. ¿Qué imagen de Docker y extensión SQL se usan para la base de datos vectorial?** Top-1: `AGENTS.md #0`, 0.8227; `U3T01.pdf #7` aparece en rango 4. El agente hace una búsqueda en inglés, responde `pgvector/pgvector:pg16` y `CREATE EXTENSION vector`, citando `U3T01.pdf #7`. Es un dato puntual que no requiere síntesis compleja; la búsqueda basta.

**Q5. ¿Cuáles son los tres modelos de embeddings del pipeline, sus dimensiones en pgvector y qué configuraciones erróneas deben evaluarse para E5 en el benchmark?** Top-1: `U3T01.pdf #3`, 0.8480, contiene el requisito de tres modelos y E5 erróneo; otros resultados describen las dimensiones. El agente realiza una llamada y construye una tabla de modelos/columnas/dimensiones, citando U3T01 #3 y AGENTS #0/#1. Su valor es integrar información repartida entre documentos.

**Q6. ¿Cuántos expedientes clínicos de cardiología incluye el corpus y qué costo por millón de tokens tiene GPT-5?** Top-1: `docs/TEAM_TASKS.md #5`, 0.8081, sin respuesta a la pregunta. El agente realiza tres búsquedas, indica falta de evidencia y devuelve citas vacías. La abstención evita interpretar scores relativamente altos como evidencia suficiente. Esta pregunta solo evalúa el corpus previo; no establece cantidades clínicas ni precios externos.

La comparación cubre recuperación suficiente, síntesis multi-documento y abstención. No presenta mediciones de latencia del LLM ni una prueba de cobertura factual de todas las respuestas. Para repetirla sobre los 12 documentos se deben guardar solicitudes, respuestas y chunks recuperados de ese nuevo corpus; no basta con copiar las citas antiguas.

## 8. QA, reproducibilidad y alcance de entrega

El registro operativo completo es `docs/QA_EVIDENCE.md`. Distingue evidencia heredada, auditoría estática, pruebas con mocks y QA con servicios/modelos reales. Los checks de esta integración verifican identidades de chunks, esquema del set, balance de queries, métricas y ausencia de patrones de credenciales en archivos revisados. No convierten la evidencia archivada en una nueva corrida.

Durante esta integración **Ruff y las 33 pruebas pasaron**, sin tests omitidos. Se levantó el stack Docker, se ingirieron los 12 documentos y se verificó que los 125 chunks coinciden en texto y número de palabras con el catálogo etiquetado. Se probaron los tres modelos desde la interfaz. Desactivar y reactivar conservaron IDs y hashes de vectores, así como las marcas de procesamiento; la búsqueda excluyó y volvió a incluir el documento respectivamente. El borrado de un archivo desechable eliminó job, chunk, embeddings y ambos archivos de storage, dejando intactos los 125 chunks del corpus.

La corrida SQL local de QA registró 1,409,024 bytes de relación total y 0.619/0.562 ms de ejecución sin/con filtro activo. Se conserva en `output/qa/sql_analysis_local.txt`, separada de las mediciones originales del benchmark. El agente se comprobó con sus diez tests mockeados y el error de clave ausente en la UI; el usuario indicó usar la comparación existente de Rivaldo para las respuestas reales con citas.

Para reproducir el stack se usa el Compose original y dependencias fijadas. Las versiones críticas de sentence-transformers, transformers, torch y kombu se conservan. En una máquina donde 8000/6379 están ocupados puede usarse un override local de puertos, sin cambiar el Compose compartido. La ingesta se realiza únicamente con los 12 archivos soportados de `corpus/`; el README no se ingesta. Los modelos deben estar descargados antes de exigir tiempos de ingesta comparables.

El protocolo incluye SHA-256 de etiquetas y catálogo. El CSV archivado tiene SHA-256 `cc334f692d848c951cbb73ae7294ed9950c7ca08462a9179ef33cbb6bef09e5d`. Las versiones exactas de pesos del Hub y hojas individuales de juicio no están registradas en esos artefactos, lo cual limita la reproducción bit a bit.

### Fuentes internas y trazabilidad

| Requisito | Fuente integrada |
| :--- | :--- |
| Enunciado y Partes 1-7 | U3T01.pdf |
| Chunking, esquema, dimensiones y ciclo de vida | docs/part1_2_design.md; app/services/chunker.py; app/db/models.py |
| Queries y protocolo humano | benchmark/labeled_queries.json; benchmark/JUDGING_PROTOCOL.md |
| Corpus y procedencia de citas | corpus/; benchmark/corpus_chunks.json |
| Tabla y desgloses de recuperación | benchmark/results/benchmark_table.md y .csv |
| Análisis y salida SQL | docs/part6_analysis.md; benchmark/results/sql_analysis_output.txt |
| Agente, prompt y seis comparaciones | docs/part7_agent_comparison.md; app/services/agent.py |
| Evidencia local y pendientes | docs/QA_EVIDENCE.md |

Las discrepancias metodológicas encontradas durante la compilación están explicitadas en el texto: balance de idioma documental, configuración ganadora por métrica, corpus distinto del agente, alcance de EXPLAIN y relevancias incompletas. No se presentan hipótesis sobre fallos como causas demostradas ni se modifican aportaciones de otros módulos desde la rama de Jona.

## Anexo A. Capturas de verificación local

Las diez capturas y los registros completos están enlazados en `docs/QA_EVIDENCE.md`. Se incluyen tres muestras del flujo comprobado; son capturas reales de la sesión del 30 de noviembre, no mockups.

### A.1 Búsqueda con E5 sobre el corpus definitivo

La pregunta q14 recupera el documento de diseño, chunk #5, con score 0.8726. El mismo resultado encabeza las búsquedas de los otros dos modelos.

![Búsqueda E5 con documento, chunk y score](../output/qa/05-search-e5.jpg)

### A.2 Documento desactivado

El badge cambia a Inactivo. La verificación de API/BD confirmó ausencia en resultados de los tres modelos y hashes de vectores idénticos al estado inicial.

![Documento desactivado desde la interfaz](../output/qa/08-deactivated.jpg)

### A.3 Documento reactivado

El badge vuelve a Activo. Se conservaron los cuatro chunks y sus hashes; no cambiaron las marcas ni la duración de procesamiento.

![Documento reactivado sin reprocesamiento](../output/qa/09-reactivated.jpg)
