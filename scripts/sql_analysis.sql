-- U3T01: PostgreSQL and pgvector storage/search analysis
-- Compatible with PostgreSQL 16 and pgvector 0.8.7.
--
-- Execution from host:
--   docker compose exec -T postgres psql -U postgres -d vector_search -v ON_ERROR_STOP=1 \
--     -f /dev/stdin < scripts/sql_analysis.sql
--
-- Execution with a temporary mount (when scripts/ is not in the container image):
--   docker compose run --rm -v "$PWD/scripts:/analysis:ro" postgres \
--     psql -U postgres -d vector_search -v ON_ERROR_STOP=1 -f /analysis/sql_analysis.sql
--
-- The first sections are read-only. The final lifecycle section uses a synthetic
-- document/chunk, EXPLAIN (ANALYZE, BUFFERS), and ROLLBACK. It never deletes or
-- modifies a real document. Measure repeated runs with psql -a -f ... and \\timing on.

\pset pager off
\set ON_ERROR_STOP on
\echo '=== PostgreSQL / pgvector versions ==='
SELECT version() AS postgresql_version,
       (SELECT extversion FROM pg_extension WHERE extname = 'vector') AS pgvector_version;

\echo '=== Document, chunk and vector counts ==='
SELECT
    (SELECT count(*) FROM document_jobs) AS total_documents,
    count(*) FILTER (WHERE status = 'COMPLETED') AS completed_documents,
    count(*) FILTER (WHERE is_active = TRUE) AS active_documents,
    count(*) FILTER (WHERE is_active = TRUE AND status = 'COMPLETED') AS active_completed_documents
FROM document_jobs;

SELECT
    (SELECT count(*) FROM document_chunks) AS total_chunks,
    count(*) FILTER (WHERE emb_u2t02 IS NOT NULL) AS u2t02_vectors,
    count(*) FILTER (WHERE emb_symmetric IS NOT NULL) AS symmetric_vectors,
    count(*) FILTER (WHERE emb_e5 IS NOT NULL) AS e5_vectors,
    count(*) FILTER (WHERE emb_u2t02 IS NOT NULL)
      + count(*) FILTER (WHERE emb_symmetric IS NOT NULL)
      + count(*) FILTER (WHERE emb_e5 IS NOT NULL) AS total_stored_model_vectors
FROM document_chunks;

SELECT
    dj.status,
    dj.is_active,
    count(dc.*) AS chunks,
    count(dc.emb_u2t02) AS u2t02_vectors,
    count(dc.emb_symmetric) AS symmetric_vectors,
    count(dc.emb_e5) AS e5_vectors
FROM document_jobs dj
LEFT JOIN document_chunks dc ON dc.document_id = dj.id
GROUP BY dj.status, dj.is_active
ORDER BY dj.status::text, dj.is_active;

\echo '=== document_chunks and index storage ==='
SELECT
    pg_size_pretty(pg_relation_size('public.document_chunks')) AS heap_size,
    pg_size_pretty(pg_indexes_size('public.document_chunks')) AS all_indexes_size,
    pg_size_pretty(pg_total_relation_size('public.document_chunks')) AS total_relation_size,
    pg_relation_size('public.document_chunks') AS heap_bytes,
    pg_indexes_size('public.document_chunks') AS all_indexes_bytes,
    pg_total_relation_size('public.document_chunks') AS total_relation_bytes;

SELECT
    pg_indexes.indexname,
    pg_size_pretty(pg_relation_size(pg_class.oid)) AS index_size,
    pg_relation_size(pg_class.oid) AS index_bytes,
    pg_indexes.indexdef
FROM pg_indexes
JOIN pg_namespace ON pg_namespace.nspname = pg_indexes.schemaname
JOIN pg_class ON pg_class.relnamespace = pg_namespace.oid
              AND pg_class.relname = pg_indexes.indexname
WHERE pg_indexes.schemaname = 'public'
  AND pg_indexes.tablename = 'document_chunks'
ORDER BY pg_relation_size(pg_class.oid) DESC, pg_indexes.indexname;

SELECT
    indexname,
    CASE
        WHEN indexdef ILIKE '%USING hnsw%' THEN 'vector_hnsw'
        WHEN indexdef ILIKE '%USING ivfflat%' THEN 'vector_ivfflat'
        WHEN indexdef ILIKE '%USING btree%' THEN 'btree'
        ELSE 'other'
    END AS index_type,
    CASE
        WHEN indexdef ILIKE '%hnsw%' OR indexdef ILIKE '%ivfflat%' THEN TRUE
        ELSE FALSE
    END AS is_vector_index
FROM pg_indexes
WHERE schemaname = 'public'
  AND tablename = 'document_chunks'
ORDER BY indexname;

\echo '=== Exact E5 cosine search (no lifecycle join) ==='
-- Uses one real E5 passage vector as query vector and LIMIT 5 in both plans.
-- This is a baseline exact scan; it does not modify the database.
EXPLAIN (ANALYZE, BUFFERS)
WITH query_vector AS MATERIALIZED (
    SELECT emb_e5::vector(768) AS vec
    FROM document_chunks
    WHERE emb_e5 IS NOT NULL
    ORDER BY id
    LIMIT 1
)
SELECT dc.id,
       dc.document_id,
       dc.chunk_index,
       dc.emb_e5 <=> query_vector.vec AS cosine_distance
FROM document_chunks dc
CROSS JOIN query_vector
WHERE dc.emb_e5 IS NOT NULL
ORDER BY dc.emb_e5 <=> query_vector.vec
LIMIT 5;

\echo '=== Same exact E5 cosine search, active and COMPLETED only ==='
-- The CTE, query vector, and LIMIT 5 are identical to the baseline query.
-- Only the lifecycle JOIN/filter is added for a fair plan comparison.
EXPLAIN (ANALYZE, BUFFERS)
WITH query_vector AS MATERIALIZED (
    SELECT emb_e5::vector(768) AS vec
    FROM document_chunks
    WHERE emb_e5 IS NOT NULL
    ORDER BY id
    LIMIT 1
)
SELECT dc.id,
       dc.document_id,
       dc.chunk_index,
       dc.emb_e5 <=> query_vector.vec AS cosine_distance
FROM document_chunks dc
JOIN document_jobs dj ON dj.id = dc.document_id
CROSS JOIN query_vector
WHERE dc.emb_e5 IS NOT NULL
  AND dj.is_active = TRUE
  AND dj.status = 'COMPLETED'
ORDER BY dc.emb_e5 <=> query_vector.vec
LIMIT 5;

\echo '=== Plan interpretation ==='
\echo 'Execution Time is wall-clock time for the executed plan, in milliseconds.'
\echo 'Buffers report shared/local/temp block reads, hits, dirtied and written.'
\echo 'Look for Seq Scan vs Index Scan/Bitmap Index Scan and vector index access.'
\echo 'Because no approximate HNSW/IVFFlat indexes exist now, an exact ORDER BY'
\echo 'will normally use a sequential scan and sort; pgvector index usage requires'
\echo 'a matching vector operator class and should be confirmed by EXPLAIN.'
\echo 'This SQL analysis is separate from the NumPy ranking used in run_benchmark.py.'

\echo '=== Safe lifecycle methodology: synthetic transaction, all writes rolled back ==='
-- This section proves and measures operations on synthetic records only.
-- It uses the real table constraints and CASCADE behavior, but ROLLBACK removes
-- every write. No existing document ID is touched.
BEGIN;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM document_jobs
        WHERE id = 'sql_analysis_synthetic_0001'
    ) THEN
        RAISE EXCEPTION 'Synthetic lifecycle ID already exists; choose another ID';
    END IF;
END;
$$;

\set lifecycle_id 'sql_analysis_synthetic_0001'

EXPLAIN (ANALYZE, BUFFERS)
INSERT INTO document_jobs (
    id, filename, file_format, file_size_bytes, storage_path,
    status, is_active, progress_percent, status_message, chunk_count,
    retry_count, created_at
)
VALUES (
    :'lifecycle_id', 'sql-analysis-synthetic.txt', 'txt', 1,
    'synthetic/sql-analysis-do-not-persist.txt',
    'COMPLETED', TRUE, 100, 'SQL analysis synthetic record', 1,
    0, clock_timestamp()
);

EXPLAIN (ANALYZE, BUFFERS)
INSERT INTO document_chunks (
    document_id, chunk_index, content, word_count, created_at
)
VALUES (
    :'lifecycle_id', 0, 'Synthetic SQL analysis chunk', 4, clock_timestamp()
);

\echo 'Ingest = job INSERT plus chunk INSERT. Repeat under the same corpus load.'

EXPLAIN (ANALYZE, BUFFERS)
UPDATE document_jobs
SET is_active = FALSE
WHERE id = :'lifecycle_id';

EXPLAIN (ANALYZE, BUFFERS)
UPDATE document_jobs
SET is_active = TRUE
WHERE id = :'lifecycle_id';

\echo 'Delete = DELETE of the synthetic job; ON DELETE CASCADE removes its synthetic chunk.'
EXPLAIN (ANALYZE, BUFFERS)
DELETE FROM document_jobs
WHERE id = :'lifecycle_id';

-- Confirm the synthetic job and cascade were the only records in this transaction.
SELECT count(*) AS synthetic_jobs_remaining
FROM document_jobs
WHERE id = :'lifecycle_id';

SELECT count(*) AS synthetic_chunks_remaining
FROM document_chunks
WHERE document_id = :'lifecycle_id';

ROLLBACK;

\echo '=== Lifecycle result ==='
\echo 'ROLLBACK completed: synthetic lifecycle records were discarded.'
\echo 'For repeated measurements use \\timing on and at least 30 warm runs.'
\echo 'Record Execution Time separately for job INSERT, chunk INSERT, deactivate,'
\echo 'reactivate, and DELETE/CASCADE. Never run this section on real document IDs.'
