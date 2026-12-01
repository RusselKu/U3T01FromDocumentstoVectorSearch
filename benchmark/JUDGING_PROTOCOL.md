# Judging Protocol — Part 5 Retrieval Benchmark (U3T01)

## 1. Corpus & Query Set Design
- **Corpus:** 12 real course documents in `corpus/` (4 PDFs, 8 TXTs), in English and Spanish, spanning U1T02, U2T02, and U3T01. The frozen catalog contains **125 chunks**; the archived SQL output reports **375 stored embeddings** across the 3 models. Chunking is fixed at `200` words with `40` words overlap. The earlier claim of a 6/6 document-language split is not supported by the manifest: query-language balance, rather than document-language balance, is the controlled variable.
- **Query set (`benchmark/labeled_queries.json`):** **24 realistic queries** balanced across language and length:
  - **12 English (`en`)**: 6 short (`q01`–`q06`), 6 long (`q07`–`q12`).
  - **12 Spanish (`es`)**: 6 short (`q13`–`q18`), 6 long (`q19`–`q24`).

## 2. Relevance Scale (Graded Judgments)
Each `(query, chunk)` pair was judged on a 3-point graded scale:
- **`grade = 2` (Highly relevant / direct answer):** The chunk directly contains the facts, numbers, or specification needed to answer the query completely.
- **`grade = 1` (Partially relevant / supporting context):** The chunk provides supporting context, partial evidence, or a secondary mention that helps answer the query.
- **`grade = 0` (Not relevant — omitted from `relevant_chunks`):** Off-topic or does not answer the query.

## 3. Who Judged, Pool Size & Disagreement Resolution
- **Judges:** Two team members (Russel Emmanuel Ku Aguilar and Jonathan Abisai Velasco Martin) independently reviewed candidate chunks for the 24 queries using the exported catalog (`benchmark/corpus_chunks.json`) and live search inspection across the 3 models. Jonathan confirmed on 2026-11-30 that both human reviewers completed this review. Automated structural QA is a separate activity, not a third human judge.
- **Chunks seen per query:** Because the complete corpus contains 125 chunks, each judge inspected the union of top-10 candidate chunks returned across the three models plus direct keyword/document verification in `corpus_chunks.json` (**15–25 candidate chunks per query** on average), ensuring that relevant chunks missed by one model were still discovered and labeled.
- **Disagreement resolution:** Any discrepancy in binary relevance (`0` vs. `>0`) or grade (`1` vs. `2`) was resolved by re-reading the full chunk text against the query requirement and agreeing on whether the chunk alone answered the question (`grade = 2`) or only provided supporting context (`grade = 1`). All final labels in `benchmark/labeled_queries.json` reflect consensus judgments.

## 4. Retrieval Metrics & Justification
All 5 configurations (`u2t02`, `symmetric`, `e5_correct`, `e5_wrong_no_prefix`, `e5_wrong_swapped`) are evaluated on the exact same 24 queries and 125 active chunks using:
- **`nDCG@5` (Primary metric):** Rewards placing highly relevant chunks (`grade = 2`) at the very top of the 5 results returned to the user and to the RAG agent (`AGENT_TOP_K = 5`), while still giving partial credit for `grade = 1` chunks.
- **`MRR@10`:** Measures how quickly the user/agent encounters the first relevant chunk (critical for factual lookups).
- **`Recall@5`:** Measures whether the top-5 window covers the required relevant chunks (directly impacts whether the RAG agent receives complete context in a single tool call).

## 5. Frozen inputs and reproducibility

The integration preserves the 24 query texts, their IDs, types, languages, and **57 positive judgments** from commit `a03219e`. This keeps the published metrics attached to the labels actually used to compute them. A positive judgment is a unique `(query_id, filename, chunk_index)` with grade 1 or 2; `chunk_index` is zero-based. Database `chunk_id` values are not label identifiers and can change after ingestion.

| Input | SHA-256 |
| :--- | :--- |
| `labeled_queries.json` | `4c752509cafc6cabe4da13b4947f1dfecc0e842b9bdf3d800449c53c4f9323e0` |
| `corpus_chunks.json` | `979d2dafe49e74405991a00773c9a8128dfe619b21c42ccc5d81e9650215fe1c` |

Before evaluating, check that every referenced `(filename, chunk_index)` resolves exactly once, filenames are unique per document, all documents are active and COMPLETED, and every chunk has all three embeddings. Compare the re-ingested text with the frozen catalog; matching counts alone do not establish matching content. Do not index this protocol, the assembled report, or new QA files into the benchmark corpus.

The `short` and `long` fields are the original task-oriented strata (compact lookups versus extended explanations), not tokenizer-derived bins. Queries include reformulations of source wording and multi-part questions, for example q07, q09, q19, q20, q21 and q24. They are not independent paired paraphrase experiments. Changing text, type, grade, chunking, corpus membership or model revision requires a new benchmark run and updated provenance.

## 6. Exact metric definitions

Let `R_q` be the set of labeled chunks with `grade > 0`, and let `g_i` be the judgment for the result at one-based rank `i` (zero for an omitted label).

- `Recall@5 = |top5 intersect R_q| / |R_q|`.
- `MRR@10 = 1 / first_relevant_rank` if a positive occurs in ranks 1 through 10, otherwise zero.
- `DCG@5 = sum((2**g_i - 1) / log2(i + 1), i=1..5)`; `nDCG@5 = DCG@5 / IDCG@5`, with the ideal ranking formed by sorting the positive grades in descending order.
- Report the arithmetic mean across evaluated queries, and the same macro average within each type/language. A query without positives is `N/A` and excluded, not scored as zero. All 24 frozen queries have positives.
- Rank by cosine similarity; the current runner breaks ties using candidates sorted by database chunk ID. Preserve the catalog/ingestion order when investigating ties.

Correct configurations use the stored embeddings; erroneous E5 configurations re-embed **both passages and queries** in memory. They never replace production vectors. The primary metric remains nDCG@5 even when a deliberately incorrect configuration happens to score highest on this small set.

## 7. Limits of the judgments and audit follow-up

The original pool description gives approximately **15-25 candidates per query per judge**. It does not contain per-query pool lists, individual grade sheets, exact totals, or a disagreement count. Those quantities cannot be recovered from the 57 final positive labels. No inter-rater agreement statistic is claimed. Omitted chunks are treated as zero by the evaluator, but an omitted label is not evidence of an explicit human negative judgment.

The integration review found cases worth re-adjudicating, without silently modifying the frozen benchmark:

| Query | Observation in the frozen catalog | Review action |
| :--- | :--- | :--- |
| q03 | The labeled report chunk #31 begins after the numeric score; other report chunks contain the score explicitly. | Recheck supporting grade and recall coverage against the full report. |
| q04 | Report chunk #14 starts at the end of the baseline table discussion; chunk #13 contains both baseline scores. | Review the neighboring chunk and the complete-answer criterion. |
| q10 | Model-card chunk #4 contains bias and single-seed limitations; the explicit language/length limitation is in chunk #3. | Review #3 before attributing all retrieval failures to the model. |
| q24 | Design chunk #2 explains the shared chunking decision; #1 contains the three token limits. | Review #1 and whether #2 alone merits grade 2 for the two-part question. |

The corpus includes previous project reports and a previous agent comparison, so some answers are repeated across documents. Pooling can miss these duplicates, and question-language labels do not imply same-language supporting documents. Results describe this educational corpus and frozen judgment pool, not exhaustive retrieval quality or generalization to unseen corpora.

For a revision, both judges should record the exact candidate set, separate grades, the disputed requirement, and the consensus decision for each changed pair; then Damian should regenerate all configurations on the same revised labels. Preserve the old table as a separately identified run instead of comparing revised labels against old metrics.
