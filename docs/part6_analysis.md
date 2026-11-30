# Part 6: Preliminary Retrieval and PostgreSQL Analysis

> **Status:** This report contains preliminary results only. The final corpus and at least 20 definitively labelled queries have not yet been completed. All numerical values below come from the current prototype setup and must not be interpreted as general system performance.

## 1. Experimental setup

The preliminary corpus contained one COMPLETED and active document, `U3T01.pdf`, with eight stored chunks. The candidate set was restricted to chunks belonging to documents with `is_active = TRUE` and `status = COMPLETED`, as required for the project benchmark.

The retrieval script evaluated the following configurations:

- `u2t02`: `RusselKuAguilar/simcse-bert-uncased-unsup`, a 768-dimensional BERT-based model.
- `symmetric`: `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, a 384-dimensional multilingual sentence-transformer.
- `e5_correct`: `intfloat/multilingual-e5-base` with `passage: ` for chunks and `query: ` for questions.
- `e5_wrong_no_prefix`: the same E5 model without prefixes.
- `e5_wrong_swapped`: the same E5 model with passage/query prefixes exchanged.

The first three configurations reuse embeddings stored in PostgreSQL. The two incorrect E5 configurations are recalculated only in memory by the benchmark script. They do not change stored vectors or database records.

The retrieval ranking is implemented with NumPy cosine similarity and is evaluated on the fixed candidate set in the benchmark script. The exact cosine searches through pgvector SQL are a separate PostgreSQL plan study: they use actual SQL execution, may have different cache and planner conditions, and must not be interpreted as another retrieval-metric run.

The preliminary test used three labelled questions: two in English and one in Spanish. One was classified as long and two as short. The implementation calculated:

- **Recall@5:** proportion of positively relevant chunks retrieved within the top five positions.
- **MRR@10:** reciprocal rank of the first relevant result within the top ten positions.
- **nDCG@5:** normalised discounted cumulative gain with graded relevance, where `grade > 0` is relevant.

The metrics are macro-averages across the three questions. Recall@5 is 1.0 for every configuration because all positive labels occur within the five retrieved candidates. This result is not strong evidence by itself, because the preliminary corpus has only eight chunks.

## 2. Retrieval results

The preliminary comparative table is shown below.

| Configuration | Recall@5 | MRR@10 | nDCG@5 | Evaluated queries |
|---|---:|---:|---:|---:|
| `u2t02` | 1.000000 | 0.611111 | 0.708017 | 3 |
| `symmetric` | 1.000000 | 0.833333 | 0.874684 | 3 |
| `e5_correct` | 1.000000 | 0.777778 | 0.792405 | 3 |
| `e5_wrong_no_prefix` | 1.000000 | 0.611111 | 0.716974 | 3 |
| `e5_wrong_swapped` | 1.000000 | 0.833333 | 0.883640 | 3 |

The complete three-query table showed that Recall@5 was perfect in every configuration. This means that the relevant chunks were available in the top five, but it does not show that each relevant chunk was ranked first or that every result was ordered optimally.

MRR@10 and nDCG@5 provide more useful ranking information in this small test. Among the correctly configured models, `symmetric` was the best preliminary model with MRR@10 0.833333 and nDCG@5 0.874684. The correct E5 configuration was in the middle, while U2T02 and no-prefix E5 had lower aggregate ranking scores.

Overall, `e5_wrong_swapped` achieved the highest preliminary nDCG@5 (0.883640) and tied for the highest MRR@10 (0.833333). This high result in a small test must not be interpreted as evidence that incorrect prefix usage is generally beneficial or that it should be used in production.

## 3. Query-level analysis

The per-query results identify differences between short, long, English and Spanish questions, but the sample is too small for statistical conclusions.

| Query | Type | Language | Relevant chunk(s) | Best preliminary observations |
|---|---|---|---|---|
| q01 | short | English | chunk 1 | U2T02, symmetric and swapped E5 reached MRR/nDCG 1.0; correct E5 reached 0.3333 MRR. |
| q02 | long | English | chunk 3 | Symmetric, correct E5, no-prefix E5 and swapped E5 all obtained MRR@10 1.0 and nDCG@5 1.0; U2T02 obtained 0.333333 MRR. |
| q03 | short | Spanish | chunks 3 and 4 | Scores varied between 0.624051 and 0.877215 nDCG; no configuration reached a perfect nDCG in this multi-relevant query. |

For short queries, the average symmetric and swapped-E5 scores were strongest by MRR/nDCG in the current table, while U2T02 and no-prefix E5 were lower. For the one long query, q02, symmetric, correct E5, no-prefix E5 and swapped E5 all obtained MRR@10 1.0 and nDCG@5 1.0. U2T02 was weaker for that particular question.

In the language breakdown, symmetric and swapped E5 reached 1.0 MRR and nDCG for both English questions. Correct E5 reached 1.0 MRR/nDCG on the one Spanish query. However, the Spanish and English groups contain only one and two questions respectively. Therefore, these observations describe preliminary behaviour, not a confirmed language-dependent ranking advantage.

## 4. E5 prefix experiment

The E5 prefix experiment showed small differences in this test:

- Correct prefixes: MRR@10 0.777778 and nDCG@5 0.792405.
- No prefix: MRR@10 0.611111 and nDCG@5 0.716974.
- Swapped prefixes: MRR@10 0.833333 and nDCG@5 0.883640 in the source table.

Correct E5 was stronger than no-prefix E5 on the aggregate metrics. This is consistent with the model's asymmetric expected format, although the difference should be tested on a much larger set.

The swapped configuration produced the highest preliminary nDCG and a tied-highest MRR. Nevertheless, this is not a result that supports using the wrong prefix in production. The incorrect configuration was not designated in advance as a general winner, and a single candidate set of eight chunks can make small ranking changes appear important. The swapped result could change when Jona's 20 or more labelled questions and a larger corpus are used.

At query level, correct E5 was weak on q01 but strong on q02 and q03. No-prefix E5 was weak on q01 and q03. Swapped E5 was perfect on q01 and q02 but lower on q03. These results show that prefix behaviour is relevant, while also demonstrating that only query-level data can reveal where a configuration succeeds or fails.

A direct query-level comparison of nDCG@5 is useful here: correct E5 versus no-prefix E5 produced 0.500000 versus 0.500000 for q01, 1.000000 versus 1.000000 for q02, and 0.877215 versus 0.650921 for q03. The degradation was therefore not uniform across queries: it was absent on q01 and q02, but substantial on q03.

## 5. U2T02 vs pretrained models

The U2T02 model had lower preliminary MRR@10 and nDCG@5 than the multilingual pretrained models. One possible reason is its training domain. It is based on unsupervised SimCSE and was trained on English SNLI data, while the project questions include Spanish and the PDF content is likely to use technical and assignment-specific terminology. Project documentation describes U2T02 as trained with a maximum of 64 tokens and uses BERT-base CLS representations. If that training and truncation context applies as documented, it may not preserve the same level of semantic information as a general sentence-transformer for longer or multilingual passages.

The symmetric multilingual model performed strongly in the preliminary run, especially for q02 and on the English subset. E5 is designed for asymmetric retrieval and may still be sensitive to the correct role prefixes. These differences may also come from document wording, chunk boundaries and the small number of relevance labels, rather than only from model quality.

If U2T02 were retrained or adapted, we would improve the following areas:

1. Use a domain-related corpus rather than a limited training set based mainly on SNLI.
2. Include multilingual pairs and specifically Spanish-English vocabulary.
3. Train with longer passages or a suitable pooling strategy, while preserving the 768-dimensional output.
4. Create positive and hard-negative pairs that resemble the assignment queries.
5. Use validation questions from a larger labelled set before changing the production configuration.

These are proposed improvements. They are not claims that retraining would necessarily overcome all differences without an experiment.

## 6. PostgreSQL storage

The real preliminary database contained:

- **1 document**: one COMPLETED and active job.
- **8 chunks** belonging to that document.
- **24 stored vectors**: eight U2T02 vectors, eight symmetric vectors and eight E5 vectors.

The `document_chunks` heap used 16 kB. The total size of its indexes was 48 kB, and the total relation size was 192 kB. The 192 kB figure measures the relation more broadly than the main heap and primary indexes alone, so it includes additional relation storage and potentially TOAST-related storage. A separate TOAST measurement would be required to determine an exact TOAST contribution; none was performed here.

The corpus currently has only three B-tree indexes: the primary key on chunk ID, an index on `document_id`, and the unique index on `(document_id, chunk_index)`. No HNSW or IVFFlat vector index was present during the preliminary inspection.

## 7. SQL execution plans

Two exact E5 cosine searches were compared with `LIMIT 5` and the same query vector:

- Search across all chunks: **0.141 ms**.
- Search with `document_jobs` JOIN and filters `is_active = TRUE` and `status = 'COMPLETED'`: **0.166 ms**.

The unfiltered plan used a sequential scan of `document_chunks`, computed exact E5 cosine distances and then performed a sort. The filtered plan used the status and document-ID B-tree indexes, although it did not use a vector index.

A `Seq Scan` is expected for exact cosine ranking in this small corpus because PostgreSQL must compare vectors and return the lowest distances. The B-tree indexes on `document_jobs.status`, `document_jobs.id` and `document_chunks.document_id` supported join and lifecycle filtering, but they do not replace an approximate-nearest-neighbour vector index.

No HNSW or IVFFlat index was identified in the current database. With pgvector 0.8.7, approximate vector indexes could be considered for larger data, but their operator class and search parameters must be configured and tested carefully.

In `EXPLAIN (ANALYZE, BUFFERS)`, **Execution Time** reports actual wall-clock execution time for the plan, while planning time is reported separately. `Buffers` shows block activity: shared buffer hits, reads, dirty blocks and, when relevant, writes. A low time and mostly shared-buffer hits can indicate cached in-memory work, not guaranteed performance at production scale. The plan should be interpreted node by node, including rows, loops, filter conditions and sort method.

These SQL timings come from a corpus of eight chunks. They are too small to compare search algorithms or to decide that lifecycle filtering is faster or slower. The benchmark ranking in NumPy is also different from the SQL execution plan: NumPy evaluated all stored candidate vectors in process, whereas pgvector SQL measured PostgreSQL planning and exact database execution.

## 8. Document lifecycle

A synthetic lifecycle transaction measured the SQL cost of one document job and one chunk. The operations and reported times were:

| Operation | Preliminary SQL Execution Time |
|---|---:|
| Synthetic document job insertion | 0.105 ms |
| Synthetic chunk insertion | 0.411 ms |
| Deactivation update | 0.165 ms |
| Reactivation update | 0.107 ms |
| Synthetic job deletion/CASCADE | 0.234 ms |

These records were inserted only for measurement and were removed by `ROLLBACK`. The delete operation also exercised the foreign-key cascade, but no real document or real chunk was removed. These measurements therefore do not include file parsing, OCR, chunking, embedding generation, Celery scheduling or file-system operations.

They are low-level PostgreSQL timings for synthetic SQL statements in the current environment. Repeated measurements would be needed because planning, caches and database load can change the observed values.

## 9. Failure case analysis

### Preliminary weakness for q01: correct E5

The first preliminary query asked: `Does the assignment allow sweeping chunking parameters?` Its relevant chunk was chunk 1.

With correct E5 prefixes, q01 obtained Recall@5 1.0, MRR@10 0.333333 and nDCG@5 0.500000. This MRR value indicates that the relevant chunk appeared in third position in the preliminary ranking rather than first. In contrast, U2T02, symmetric and swapped E5 reached 1.0 for MRR and nDCG on this query.

This is a preliminary ranking weakness for correct E5, not a complete retrieval failure, because Recall@5 was 1.0 and the relevant chunk was present in the top five. It is not possible to conclude that correct E5 is generally weak. The result reflects only one short question and one relevant chunk. The wording may overlap with multiple assignment sections, and the underlying chunk labels must be reviewed before assigning a definitive failure.

### Preliminary weakness for q02: U2T02

The second preliminary query asked which embedding models were required in Part 4 and which incorrect E5 configurations should be tested. Its relevant chunk was chunk 3.

U2T02 obtained Recall@5 1.0, MRR@10 0.333333 and nDCG@5 0.500000. The MRR value means that the relevant chunk appeared in third position in the preliminary ranking. Symmetric, correct E5, no-prefix E5 and swapped E5 all reached 1.0 for MRR and nDCG on this question.

This is a preliminary ranking weakness for U2T02, not a complete retrieval failure, because Recall@5 was 1.0 and the relevant chunk was retrieved within the top five. U2T02 may be affected by the long English phrasing, technical terminology or domain mismatch. A final conclusion requires the complete corpus and at least 20 labelled questions.

## 10. Limitations and next steps

The current evidence has several important limitations:

- It covers only one PDF-like document and eight chunks.
- It covers only three labelled queries: two English and one Spanish, with only one long query.
- Recall@5 was 1.0 for every configuration, so the main discriminatory information came from ranking metrics.
- The preliminary Q/A set is not the required final labelled set.
- The SQL timings are single observations on a very small table and were affected by cache and local load.
- The exact SQL search has no vector index yet.
- The E5 swapped result must not be treated as a general improvement.

Before producing the definitive Part 6 analysis, Jona should provide the final `benchmark/labeled_queries.json` with at least 20 queries, including short, long and multilingual/paraphrased cases. The benchmark should then be rerun against the final 10–25 document corpus. The next steps are to:

1. Replace the preliminary table with the final benchmark output.
2. Add per-query, per-type and per-language analysis with more reliable sample sizes.
3. Repeat SQL searches and lifecycle measurements under warm and repeated conditions.
4. Consider pgvector HNSW or IVFFlat indexes only after the corpus reaches a meaningful scale.
5. Resolve all query labels without ambiguity and document the judging protocol.

The final report should repeat the ranking and storage observations only after those data are available.
