# Judging Protocol — Part 5 Retrieval Benchmark (U3T01)

## 1. Corpus & Query Set Design
- **Corpus:** 12 real course documents in `corpus/` (4 PDFs, 8 TXTs; 6 English, 6 Spanish) spanning U1T02, U2T02, and U3T01. Indexed with the single declared chunking configuration (`200` words, `40` words overlap) -> **125 active chunks** (**375 stored embeddings** across the 3 models).
- **Query set (`benchmark/labeled_queries.json`):** **24 realistic queries** balanced across language and length:
  - **12 English (`en`)**: 6 short (`q01`–`q06`), 6 long (`q07`–`q12`).
  - **12 Spanish (`es`)**: 6 short (`q13`–`q18`), 6 long (`q19`–`q24`).

## 2. Relevance Scale (Graded Judgments)
Each `(query, chunk)` pair was judged on a 3-point graded scale:
- **`grade = 2` (Highly relevant / direct answer):** The chunk directly contains the facts, numbers, or specification needed to answer the query completely.
- **`grade = 1` (Partially relevant / supporting context):** The chunk provides supporting context, partial evidence, or a secondary mention that helps answer the query.
- **`grade = 0` (Not relevant — omitted from `relevant_chunks`):** Off-topic or does not answer the query.

## 3. Who Judged, Pool Size & Disagreement Resolution
- **Judges:** Two team members (Russel Ku Aguilar and Jonathan Velasco Martin) independently reviewed candidate chunks for the 24 queries using the exported catalog (`benchmark/corpus_chunks.json`) and live search inspection across the 3 models.
- **Chunks seen per query:** Because the complete corpus contains 125 chunks, each judge inspected the union of top-10 candidate chunks returned across the three models plus direct keyword/document verification in `corpus_chunks.json` (**15–25 candidate chunks per query** on average), ensuring that relevant chunks missed by one model were still discovered and labeled.
- **Disagreement resolution:** Any discrepancy in binary relevance (`0` vs. `>0`) or grade (`1` vs. `2`) was resolved by re-reading the full chunk text against the query requirement and agreeing on whether the chunk alone answered the question (`grade = 2`) or only provided supporting context (`grade = 1`). All final labels in `benchmark/labeled_queries.json` reflect consensus judgments.

## 4. Retrieval Metrics & Justification
All 5 configurations (`u2t02`, `symmetric`, `e5_correct`, `e5_wrong_no_prefix`, `e5_wrong_swapped`) are evaluated on the exact same 24 queries and 125 active chunks using:
- **`nDCG@5` (Primary metric):** Rewards placing highly relevant chunks (`grade = 2`) at the very top of the 5 results returned to the user and to the RAG agent (`AGENT_TOP_K = 5`), while still giving partial credit for `grade = 1` chunks.
- **`MRR@10`:** Measures how quickly the user/agent encounters the first relevant chunk (critical for factual lookups).
- **`Recall@5`:** Measures whether the top-5 window covers the required relevant chunks (directly impacts whether the RAG agent receives complete context in a single tool call).
