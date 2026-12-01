# Part 6: Definitive Retrieval Benchmark and PostgreSQL / `pgvector` Analysis

**Corpus:** 12 real bilingual course documents (`corpus/`, 4 PDFs + 8 TXTs; 6 English + 6 Spanish) → **125 active chunks** (`200` words, `40` words overlap) → **375 stored vectors** (`125` per model).  
**Query Set:** **24 labeled queries** (`benchmark/labeled_queries.json`: 12 English + 12 Spanish; 12 short + 12 long) with graded consensus judgments (`benchmark/JUDGING_PROTOCOL.md`).  
**Artifacts:** `benchmark/results/benchmark_table.md`, `benchmark/results/benchmark_table.csv`, `benchmark/results/sql_analysis_output.txt`.

---

## 1. Overall Winner & Segment Breakdown

### Unified Benchmark Table (24 Queries, 125 Active Chunks)

| Configuration | Model & Prefix Setting | Recall@5 | MRR@10 | nDCG@5 | Queries |
| :--- | :--- | ---: | ---: | ---: | ---: |
| `u2t02` | `RusselKuAguilar/simcse-bert-uncased-unsup` (768d, symmetric) | 0.2743 | 0.3705 | 0.2880 | 24 |
| `symmetric` | `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` (384d, symmetric) | 0.4688 | 0.5386 | 0.4276 | 24 |
| **`e5_correct`** | **`intfloat/multilingual-e5-base` (768d, `passage:` / `query:`)** | **0.5590** | **0.5819** | 0.4672 | 24 |
| `e5_wrong_no_prefix` | `intfloat/multilingual-e5-base` (wrong: no prefixes) | 0.5451 | 0.5782 | **0.4709** | 24 |
| `e5_wrong_swapped` | `intfloat/multilingual-e5-base` (wrong: `query:` on chunks, `passage:` on queries) | 0.4931 | 0.5608 | 0.4249 | 24 |

### Which model wins overall?
Among the valid production configurations, **`e5_correct` (`intfloat/multilingual-e5-base` with `"passage: "` on stored chunks and `"query: "` on user queries)** wins overall on every metric:
- **Recall@5:** `0.5590` vs. `0.4688` (`symmetric`, **+9.03 pts**) and `0.2743` (`u2t02`, **+28.47 pts**).
- **MRR@10:** `0.5819` vs. `0.5386` (`symmetric`, **+4.34 pts**) and `0.3705` (`u2t02`, **+21.15 pts**).
- **nDCG@5:** `0.4672` vs. `0.4276` (`symmetric`, **+3.96 pts**) and `0.2880` (`u2t02`, **+17.91 pts**).

### Where does each model win? (Query Length & Language)

| Segment (n=12 each) | `u2t02` (R@5 / MRR@10 / nDCG@5) | `symmetric` (R@5 / MRR@10 / nDCG@5) | `e5_correct` (R@5 / MRR@10 / nDCG@5) | Winner |
| :--- | :---: | :---: | :---: | :--- |
| **Short queries** | 0.2222 / 0.2993 / 0.2310 | 0.4931 / **0.6022** / 0.4445 | **0.5347** / 0.5875 / **0.5039** | `e5_correct` (Recall & nDCG); `symmetric` (MRR@10) |
| **Long queries** | 0.3264 / 0.4417 / 0.3451 | 0.4444 / 0.4750 / 0.4107 | **0.5833** / **0.5764** / **0.4305** | **`e5_correct`** across all 3 metrics |
| **English (`en`)** | 0.3264 / 0.4889 / 0.3500 | 0.4514 / **0.5536** / **0.4106** | **0.5069** / 0.5458 / 0.3822 | `symmetric` (MRR & nDCG); `e5_correct` (Recall@5) |
| **Spanish (`es`)** | 0.2222 / 0.2521 / 0.2261 | 0.4861 / 0.5236 / 0.4447 | **0.6111** / **0.6181** / **0.5522** | **`e5_correct`** by a wide margin |

- **Long vs. short queries:** `e5_correct` pulls away sharply on **long queries** (+13.89 pts Recall@5 and +10.14 pts MRR@10 over `symmetric`). This matches architecture limits: `multilingual-e5-base` supports up to **512 tokens** (seeing the full 200-word chunk), whereas `paraphrase-multilingual-MiniLM-L12-v2` truncates at **128 tokens** and `u2t02` was trained at **64 tokens**.
- **English vs. Spanish:** On English queries, `symmetric` is competitive with (and slightly ahead of) `e5_correct` on top-rank precision (`MRR@10 = 0.5536` vs. `0.5458`), and `u2t02` achieves its best performance (`MRR@10 = 0.4889`). On **Spanish queries**, `e5_correct` dominates (`0.6111` Recall@5 / `0.5522` nDCG@5), while `u2t02` collapses (`MRR@10` drops nearly in half from `0.4889` to `0.2521`).

### What did the wrong E5 configurations cost, and is the cost uniform?
- **`e5_wrong_swapped` (`query:` on passages, `passage:` on queries):** Clear aggregate degradation vs. `e5_correct`: **-6.60 pts Recall@5** (`0.5590 -> 0.4931`), **-2.11 pts MRR@10** (`0.5819 -> 0.5608`), and **-4.22 pts nDCG@5** (`0.4672 -> 0.4249`). The penalty is harshest on **short queries** (**-10.42 pts Recall@5**, **-8.32 pts nDCG@5**) and **English queries** (**-10.42 pts Recall@5**).
- **`e5_wrong_no_prefix` (no prefixes on either side):** Milder aggregate drop on Recall@5 (**-1.39 pts**) and MRR@10 (**-0.38 pts**), with a slight +0.37 pt nDCG@5 fluctuation due to rank swaps on 2 queries (`q05`, `q18`).
- **The cost is NOT uniform across queries:**
  - On `q02` (*"Why does U1T02 use PostgreSQL instead of SQLite..."*), `e5_correct` achieves `Recall@5 = 1.00, MRR@10 = 0.50, nDCG@5 = 0.6309`, whereas `e5_wrong_swapped` drops to `Recall@5 = 0.00, MRR@10 = 0.1667, nDCG@5 = 0.00` (the relevant chunk falls out of top-5 to rank #6).
  - On `q06` (*"What happens to a document's chunks when it is deleted..."*), `e5_correct` gets `Recall@5 = 0.3333` while both `e5_wrong_no_prefix` and `e5_wrong_swapped` drop to `0.0000`.
  - On `q13` (short ES chunking query), `e5_correct` retrieves the answer (`Recall@5 = 0.3333`), while `e5_wrong_swapped` drops to `0.0000`.
  - Conversely, on lexically specific queries (`q08` on InfoNCE `tau`, `q14` on bytes per vector in `pgvector`), all three E5 modes score `1.0000`.

---

## 2. Our U2T02 Model (`simcse-bert-uncased-unsup`) vs. Pretrained Models

### Where it loses and why
`RusselKuAguilar/simcse-bert-uncased-unsup` trails both pretrained models overall (`Recall@5 = 0.2743`, `MRR@10 = 0.3705`, `nDCG@5 = 0.2880`), with two clear structural weaknesses:
1. **Language mismatch (English-only training):** Built on `bert-base-uncased` and trained exclusively on **165,528 English sentences from SNLI**. On Spanish queries (`q13`–`q24`), its `MRR@10` collapses to `0.2521` (scoring `0.0000` on 5 of 12 Spanish queries: `q16`, `q17`, `q18`, `q20`, `q23`), whereas both `symmetric` and `e5_correct` are multilingual encoders.
2. **Severe sequence-length truncation (`max_seq_length = 64` tokens):** Our chunks are 200 words (~260–320 subword tokens). Because `simcse-bert-uncased-unsup` was trained with a 64-token cap on short Flickr30k image captions, any answer located in the middle or second half of a 200-word chunk is invisible to the model.
3. **Training objective & domain mismatch:** Unsupervised SimCSE (dropout-only positives, in-batch random negatives on photo captions) optimizes symmetric sentence similarity rather than asymmetric query-to-passage retrieval on technical software/ML documentation. As documented in its U2T02 model card, it over-rates topical/template overlap rather than exact entity/fact matching.

### What we would change if retraining it for this corpus
1. **Backbone:** Switch from `bert-base-uncased` to a multilingual backbone (e.g., `xlm-roberta-base` or `bert-base-multilingual-cased`) to cover both Spanish and English technical terms.
2. **Sequence length:** Increase `max_seq_length` from `64` to **`384`–`512` tokens** so full 200-word chunks are encoded without truncation.
3. **Training objective & data:** Move from unsupervised SNLI captions to **asymmetric contrastive retrieval training** on `(query, positive_passage, hard_negative_passage)` triplets from bilingual technical/QA datasets (e.g., mMARCO / MIRACL + domain-specific technical Q&A pairs) with mined BM25/dense hard negatives and role prefixes (`query:` / `passage:`).

---

## 3. Store Size, Exact Query Cost (`EXPLAIN ANALYZE`), and Lifecycle Costs

Measured directly on PostgreSQL `16.16` + `pgvector 0.8.7` (`benchmark/results/sql_analysis_output.txt`) over the definitive corpus:

### Store Size & Vector Count
- **Documents:** `12` (`12` `COMPLETED`, `12` active)
- **Chunks:** `125` rows in `document_chunks`
- **Vectors stored:** **`375` vectors** (`125` × `emb_u2t02` [768d] + `125` × `emb_symmetric` [384d] + `125` × `emb_e5` [768d])
- **Storage footprint (`document_chunks`):**
  - Main heap (`pg_relation_size`): **`176 kB`** (`180,224` bytes)
  - Indexes (`pg_indexes_size` — 3 B-tree indexes: PK, `document_id`, unique `(document_id, chunk_index)`): **`48 kB`** (`49,152` bytes)
  - **Total relation size (`pg_total_relation_size`, including TOAST for vectors + text):** **`1,304 kB`** (`1,335,296` bytes ≈ **1.27 MB**). This aligns closely with our theoretical calculation of ~7.5 KB of vector data + ~1.4 KB text per chunk (`125 × ~9 KB ≈ 1.13 MB` plus PostgreSQL page/TOAST overhead).
  - **Vector indexes:** None (exact cosine search `<=>`, ideal for unbiased benchmark evaluation at this scale).

### Exact Query Cost: `EXPLAIN (ANALYZE, BUFFERS)` Normal vs. Active-Only Filter

| Query Variant (`LIMIT 5`, E5 `<=>`) | Plan Structure | Shared Buffer Hits | Planning Time | Execution Time |
| :--- | :--- | ---: | ---: | ---: |
| **Normal exact search** (all chunks, no lifecycle join) | `Limit -> Sort (top-N heapsort, 26 kB) -> Nested Loop -> Seq Scan on document_chunks (125 rows)` | 777 | `0.087 ms` | **`0.610 ms`** |
| **Active-only exact search** (`JOIN document_jobs` where `is_active = TRUE AND status = 'COMPLETED'`) | `Limit -> Sort (top-N heapsort, 26 kB) -> Hash Join -> Seq Scan on document_chunks (125 rows) + Hash (10 kB) on document_jobs (12 rows)` | 775 | `0.172 ms` | **`0.568 ms`** |

**Interpretation:** At 125 chunks, an exact cosine scan computes 125 768-dimensional inner products in **~0.6 ms** entirely in shared memory (`shared hit`, 0 disk reads). Adding the `JOIN document_jobs` with `is_active = TRUE AND status = 'COMPLETED'` adds a tiny `10 kB` hash table over 12 job rows and virtually **zero latency overhead** (`0.568 ms` vs `0.610 ms`, within run-to-run noise). Both plans use `Seq Scan` on `document_chunks` because exact ranking without HNSW/IVFFlat must score every active chunk.

### Cost of Each Lifecycle Operation (Measured in Safe Rolled-Back Transaction)

| Lifecycle Operation | SQL / Pipeline Mechanism | Measured DB Execution Time | Complexity / Notes |
| :--- | :--- | ---: | :--- |
| **Ingest (`upload -> parse -> chunk -> embed -> insert`)** | Async Celery job (`1.5s–17.5s` wall-clock per doc on CPU for parsing + 3-model embedding) + `INSERT document_jobs` + `INSERT document_chunks` | `0.055 ms` (job INSERT) + `0.201 ms` (chunk INSERT + FK check) | Dominated by CPU embedding generation (~99.9% of latency); DB writes are sub-millisecond. |
| **Deactivate (`PATCH /deactivate`)** | `UPDATE document_jobs SET is_active = FALSE WHERE id = $1` | **`0.074 ms`** | **O(1)** independent of chunk count; chunks and embeddings remain untouched. |
| **Reactivate (`PATCH /activate`)** | `UPDATE document_jobs SET is_active = TRUE WHERE id = $1` | **`0.032 ms`** | **O(1)** with **zero reprocessing** and zero Celery tasks enqueued. |
| **Delete (`DELETE /documents/{id}`)** | `DELETE FROM document_jobs WHERE id = $1` (triggers `ON DELETE CASCADE` on `document_chunks`) + `os.remove()` on `storage/` | **`0.074 ms`** (incl. `0.062 ms` FK cascade trigger) | Atomic DB cleanup of chunks & all 3 vector columns + filesystem cleanup. |

---

## 4. Failure Case Analysis (3 Real Failure Cases)

### Failure Case 1 — `q10` (English Long): Model Card Limitations Missed by All 5 Configurations
- **Query:** *"What data and architectural limitations are documented in the Hugging Face model card for RusselKuAguilar/simcse-bert-uncased-unsup?"*
- **Relevant chunk:** `U2T02_Model_Card_Unsup.txt`, `chunk #4` (explicitly lists *"English only, max 64 tokens"*, *"Biases"*, *"Single seed"*) and `chunk #1`.
- **Observed result:** **All 5 configurations scored `Recall@5 = 0.0000`, `MRR@10 = 0.0000`, `nDCG@5 = 0.0000`** (relevant chunk ranked outside top-10).
- **Root cause:** Because the query explicitly includes the identifier `RusselKuAguilar/simcse-bert-uncased-unsup` and the phrase `Hugging Face model card`, dense encoders heavily weight chunks that repeat the repo ID and the phrase *"Model Card"* (`U2T02_Model_Card_Unsup.txt#0`, `U2T02_SimCSE_README.txt`, `U3T01_AGENTS_Guide.txt`). Meanwhile, `chunk #4` starts mid-section after the header and never repeats the model's repository ID, illustrating classic **context loss across chunk boundaries** (a problem mitigated by prepending document/section titles to chunks).

### Failure Case 2 — `q23` (Spanish Long): Markdown Table Outranked by Prose Discussions
- **Query:** *"¿Cómo se repartió la propiedad de archivos y ramas entre los integrantes del equipo en AGENTS.md para evitar conflictos de merge?"*
- **Relevant chunk:** `U3T01_AGENTS_Guide.txt`, `chunk #3` (contains the exact file-ownership and branch table for Bianca, Rivaldo, Damian, and Jona).
- **Observed result:** **All 5 configurations scored `0.0000`** across Recall@5, MRR@10, and nDCG@5.
- **Root cause:** `U3T01_AGENTS_Guide.txt#3` is formatted as a dense Markdown pipe-table (`| Integrante | Rama | ... |`) packed with file paths (`app/api/v1/documents.py`, `scripts/run_benchmark.py`). Meanwhile, prose chunks in `U3T01_Part7_Agent_Comparison.txt` and `U3T01_Part1_2_Design.txt` repeatedly mention `AGENTS.md`, `feature/*`, and team member names in natural Spanish sentences, causing every dense model to score those prose chunks higher than the raw Markdown table.

### Failure Case 3 — `q03` (English Short): Numeric Fact Buried in a Table vs. Prose Mentions
- **Query:** *"What STS-B test Spearman score did unsupervised SimCSE achieve?"*
- **Relevant chunk:** `U2T02_Model_Card_Unsup.txt`, `chunk #2` (`67.32` in the STS-B evaluation table).
- **Observed result:** `u2t02`, `symmetric`, and `e5_correct` all scored **`Recall@5 = 0.0000`** (`MRR@10 = 0.1000`–`0.1429`, placing the relevant chunk at ranks #7–#10).
- **Root cause:** Across 125 chunks, dozens of chunks in `U2T02_SimCSE_Final_Report.pdf` and `U2T02_Supervised_Results_Jonav.txt` discuss *"STS-B"*, *"Spearman"*, and *"SimCSE"* (often supervised results like `79.02` or paper baselines like `76.85`). Without lexical/BM25 hybrid reranking or query expansion, dense embeddings struggle to distinguish *"unsupervised SimCSE"* from *"supervised SimCSE"* when both share almost identical vocabulary.
