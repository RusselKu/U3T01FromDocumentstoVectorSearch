# Corpus Definitivo U3T01 (12 Documentos, 125 Chunks, 375 Vectores)

Corpus bilingüe (6 documentos en inglés + 6 documentos en español; 4 PDFs + 8 TXTs) compuesto por documentos reales del curso (U1T02, U2T02 y U3T01).

| # | Archivo | Formato | Idioma | Chunks (200w / 40 overlap) |
| :-: | :--- | :-: | :-: | --: |
| 1 | `U1T02.pdf` | PDF | EN | 3 |
| 2 | `U1T02_Document_Intelligence_Report.pdf` | PDF | ES | 21 |
| 3 | `U1T02_Pipeline_README.txt` | TXT | EN | 7 |
| 4 | `U2T02_CPU_QA_Checklist.txt` | TXT | EN | 5 |
| 5 | `U2T02_Model_Card_Unsup.txt` | TXT | EN | 5 |
| 6 | `U2T02_SimCSE_Final_Report.pdf` | PDF | EN | 33 |
| 7 | `U2T02_SimCSE_README.txt` | TXT | EN | 6 |
| 8 | `U2T02_Supervised_Results_Jonav.txt` | TXT | ES | 8 |
| 9 | `U3T01.pdf` | PDF | EN | 8 |
| 10 | `U3T01_AGENTS_Guide.txt` | TXT | ES | 4 |
| 11 | `U3T01_Part1_2_Design.txt` | TXT | ES | 9 |
| 12 | `U3T01_Part7_Agent_Comparison.txt` | TXT | ES | 16 |
| **Total** | **12 documentos** | **4 PDF / 8 TXT** | **6 EN / 6 ES** | **125 chunks (375 vectores)** |

## Cómo reproducir la ingesta limpia
```bash
docker compose exec -T api python scripts/ingest_corpus.py \
  --corpus-dir /app/corpus \
  --api-url http://localhost:8000 \
  --export-chunks /app/benchmark/corpus_chunks.json
```
