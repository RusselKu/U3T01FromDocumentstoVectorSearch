# Evidencias de QA - U3T01

Fecha local: **30 de noviembre de 2026**, America/Mexico_City. Los timestamps de PostgreSQL y contenedores están en UTC y pueden mostrar 1 de diciembre. Base: `a03219e86d2901cac729b7e6ce2b4bf18ba3d390`. Rama: `feature/jona-queries-qa-report`.

Este registro contiene verificaciones ejecutadas durante la compilación de Jona. Las capturas son nuevas, tomadas sobre el stack local; las capturas ofrecidas por Bianca no se adjuntaron al chat. La comparación de seis preguntas de Rivaldo se incorpora como evidencia heredada, con su corpus y configuración originales.

## 1. Entorno y comandos

Docker Desktop, contenedores Linux; Python 3.11.18, PostgreSQL 16.16, pgvector 0.8.7, CPU. El Compose original valida con `docker compose config -q`. Se construyó la imagen desde cero con `docker compose up --build -d`; el primer arranque encontró 6379 ocupado por otro proyecto. Se resolvió mediante un override temporal de puertos, sin modificar el Compose compartido ni detener otros proyectos:

| Servicio | Dirección local de esta sesión |
| :--- | :--- |
| API / interfaz | http://127.0.0.1:18000 |
| PostgreSQL | 127.0.0.1:15432 |
| Redis | 127.0.0.1:16379 |
| Flower | http://127.0.0.1:15555 |

```bash
docker compose config -q
docker compose exec -T api pip install -r requirements-dev.txt
docker compose exec -T api sh -c "ruff check app tests && pytest -v"
```

El override y los scripts auxiliares de auditoría son archivos temporales locales. Las evidencias publicadas están en `output/qa/`. No se creó ni se publicó una clave LLM. El usuario indicó expresamente continuar con mocks y la evidencia existente del agente.

## 2. Checks automatizados

| Check | Resultado | Evidencia |
| :--- | :--- | :--- |
| Compose original | PASS, exit 0 | `docker compose config -q` |
| Ruff | PASS | [test_results.txt](../output/qa/test_results.txt) |
| Pytest completo | **33 passed, 6 warnings**, sin skips, 2.02 s en la última corrida | [test_results.txt](../output/qa/test_results.txt) |
| Ciclo de vida y búsqueda en pgvector real | 14 pruebas aprobadas, vectores sintéticos; transacciones revertidas | Mismo log |
| Agente con cliente LLM mockeado | 10 pruebas aprobadas; citas, presupuesto, top_k y errores de configuración | Mismo log |
| Set etiquetado | 24 IDs y textos únicos; 57 positivos sobre 52 chunks; todas las referencias válidas | [audit.json](../output/qa/audit.json) |
| Balance de queries | 12 EN / 12 ES; 12 short / 12 long | Mismo JSON |
| CSV | 145 filas; 5 configuraciones, 120 filas por query y desgloses; medias consistentes a precisión publicada | Mismo JSON |
| Fórmulas | Recall, MRR y nDCG contrastados con ejemplos calculables de forma independiente | Mismo JSON |
| Prompt del reporte | Coincide exactamente con `AGENT_SYSTEM_PROMPT` del código | Mismo JSON |
| Credenciales | Sin patrones reconocidos de claves en archivos revisados; `.env` no versionado | Mismo JSON; alcance descrito en sección 7 |

Las advertencias de pytest son deprecaciones de AnyIO/Starlette y objetos SWIG; no hubo fallos. Los tests con embeddings sintéticos y LLM mockeado comprueban lógica, no calidad del modelo ni funcionamiento de un proveedor externo.

## 3. Corpus e ingesta real

Los tres modelos se descargaron en `hf_cache`; una llamada de inicialización produjo dimensiones **768 / 384 / 768**. Revisiones observadas en los refs del caché:

| Modelo | Revisión usada en este QA |
| :--- | :--- |
| U2T02 | `a7f72ac3947cd5dc3495a588a7c526364111a00b` |
| MiniLM | `e8f8c211226b894fcb81acc59f3b34ba3efd5f42` |
| E5 | `d128750597153bb5987e10b1c3493a34e5a4502a` |

Se subió `U3T01_AGENTS_Guide.txt` mediante el selector de archivo y el botón de la UI. La respuesta mostró PENDING; después se observó PROCESSING al 75% y finalmente COMPLETED con 4 chunks. El resto del corpus se subió por la API evitando duplicados. Los **12 jobs terminaron COMPLETED**; se compararon los 125 textos y `word_count` con el catálogo congelado, usando `(filename, chunk_index)` y excluyendo IDs de base de datos. Coincidencia completa. La salida SQL confirmó **375 vectores no nulos**. Los tiempos de primera ingesta incluyen descarga/carga de modelos: el primer documento tardó 153.206 s, que no debe compararse con una corrida de caché caliente.

Registro de jobs: [ingestion.json](../output/qa/ingestion.json).

![Carga aceptada y job en PENDING](../output/qa/02-upload-processing.jpg)

![Doce documentos completados con conteos de chunks](../output/qa/04-corpus-completed.jpg)

## 4. Los cinco requisitos de interfaz

| Requisito | Acción y resultado observado |
| :--- | :--- |
| Subir documentos | Selector + botón de procesamiento: archivo aceptado y job PENDING; terminó COMPLETED. |
| Ver estado | UI mostró PENDING, PROCESSING, COMPLETED, porcentaje y cantidad de chunks. |
| Desactivar / reactivar | Botones cambiaron el badge; búsqueda y hashes se verificaron por separado en los tres modelos. |
| Eliminar | Botón y confirmación eliminaron el documento de QA; API, BD y archivos se verificaron después. |
| Buscar | La misma pregunta q14 produjo cinco resultados con archivo, chunk y score para los tres modelos. |

Query de búsqueda: **¿Cuántos bytes ocupa cada vector en pgvector por chunk?** En los tres modelos, top-1 fue `U3T01_Part1_2_Design.txt`, chunk #5. Scores observados: E5 **0.8726**, MiniLM **0.6176**, U2T02 **0.8178**. Estos valores no son probabilidades y no se comparan como una escala calibrada entre encoders. Las latencias de UI observadas fueron 44/24/33 ms en esta consulta con caché caliente; no constituyen un benchmark de rendimiento.

![Búsqueda E5](../output/qa/05-search-e5.jpg)

![Búsqueda MiniLM simétrico](../output/qa/06-search-symmetric.jpg)

![Búsqueda del modelo U2T02](../output/qa/07-search-u2t02.jpg)

### Desactivación y reactivación

Documento: `U3T01_AGENTS_Guide.txt`, job `35d418b8-50e5-44e6-b215-dce0928d2711`. Se registró el estado original, IDs y hash de las tres columnas vectoriales de cada uno de sus cuatro chunks. Una consulta dirigida al documento con `top_k=50` lo incluía con los tres modelos.

Tras pulsar **Desactivar**, el badge mostró Inactivo, no apareció en búsquedas de ninguno de los tres modelos y se mantuvieron los cuatro IDs y hashes. Tras **Reactivar**, el badge volvió a Activo y las tres búsquedas recuperaron el documento. Permanecieron idénticos `started_at`, `completed_at`, duración, IDs y hashes: no hubo reprocesamiento observable. Los tests también verifican que no se encola una tarea en la reactivación.

Snapshots: [baseline.json](../output/qa/baseline.json), [inactive.json](../output/qa/inactive.json), [reactivated.json](../output/qa/reactivated.json).

![Documento desactivado](../output/qa/08-deactivated.jpg)

![Documento reactivado](../output/qa/09-reactivated.jpg)

### Eliminación

Se creó un archivo desechable `QA_JONA_DISPOSABLE.txt` y se esperó COMPLETED: un chunk con tres embeddings, archivo original y TXT extraído presentes. Se usó el botón Eliminar y su confirmación. Después: job 404, cero chunks asociados, ambos archivos ausentes. El corpus regresó a **12 documentos, 125 chunks y 375 vectores**. No se eliminó ningún documento del benchmark.

Snapshots: [delete-baseline.json](../output/qa/delete-baseline.json), [deleted.json](../output/qa/deleted.json).

![Historial después de eliminar el archivo desechable](../output/qa/10-after-delete.jpg)

## 5. Agente: alcance real de la verificación

La UI envía la pregunta a `/api/v1/agent/ask` y muestra el error claro de configuración cuando no existe `LLM_API_KEY`. Las diez pruebas con mocks verifican loop, presupuesto, citas estructuradas y errores. Se incorporó al reporte la comparación de seis queries de Rivaldo con Groq / `openai/gpt-oss-120b`, temperatura 0.2, máximo cuatro herramientas y top-5.

**No se ejecutaron nuevas llamadas a un LLM real ni se capturó una nueva respuesta con citas del corpus definitivo.** El usuario eligió continuar con mocks y evidencia existente. La comparación heredada usa cinco documentos/24 chunks; no se atribuye a los 12 documentos/125 chunks. Tampoco se fabricó una captura de respuesta exitosa.

![Error de configuración del agente sin clave](../output/qa/01-agent-no-key.jpg)

## 6. SQL y EXPLAIN local

Se ejecutó `scripts/sql_analysis.sql` sin modificarlo. Su sección de ciclo de vida crea un registro sintético y termina con ROLLBACK. Salida íntegra: [sql_analysis_local.txt](../output/qa/sql_analysis_local.txt).

| Medida | Corrida local de QA |
| :--- | ---: |
| Chunks / vectores | 125 / 375 |
| Heap | 237,568 bytes |
| Índices | 65,536 bytes |
| Relación total | 1,409,024 bytes |
| EXPLAIN sin filtro, Execution Time | 0.619 ms |
| EXPLAIN activos + COMPLETED, Execution Time | 0.562 ms |
| INSERT job / chunk sintético | 0.049 / 0.144 ms |
| Desactivar / reactivar sintético | 0.056 / 0.027 ms |
| Eliminar sintético | 0.063 ms |

Los tamaños físicos difieren de los archivados debido al historial de esta base, que también ejecutó tests revertidos. Las cifras archivadas de Damian permanecen identificadas en el reporte. Los tiempos SQL excluyen embedding, HTTP, OCR y LLM; una corrida no demuestra una ventaja del filtro. Los planes completos y buffers se conservan en el TXT.

## 7. Reporte, seguridad y límites

`docs/REPORT.md` contiene las Partes 1-7, tabla única, seis comparaciones, nombres completos de los cinco integrantes y referencias a evidencia. Se exportó a `output/pdf/U3T01_Reporte_Integrado.pdf` y se renderizó para inspección visual de cada página.

Se inspeccionaron archivos versionados, texto de los PDF fuente y nuevos entregables con patrones de claves OpenAI/Groq/Hugging Face/GitHub y llaves privadas. Se comprobó que `.env` no está versionado. No hubo coincidencias en los archivos escaneados. Es una comprobación del contenido actual; no constituye una auditoría de todo el historial Git ni prueba que un token de formato desconocido no exista.

Las 24 queries y 57 etiquetas humanas se conservaron para mantener trazabilidad con los resultados publicados. Hay observaciones de re-adjudicación de q03/q04/q10/q24 en el protocolo; corregirlas exige recalcular todas las configuraciones. Este PR no introduce nuevos resultados de recuperación ni sustituye el trabajo de los jueces humanos.
