| Agent Design | Pattern family | Graph<br>F1 | E-Adj.<br>F1 | Proof<br>Completion | Multi-Source<br>Coverage | Provider<br>cost (USD) | Pipeline<br>time (s) | Graphs<br>published |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Hackathon Baseline | Single-pass | 87.1% | 80.6% | 48.6% | 32.7% | 0.016 | 51 | 63/68 |
| Evidence-Focused Extraction | Single-pass | 82.6% | 78.3% | 57.0% | 48.7% | 0.032 | 69 | 61/68 |
| Extraction + Name Resolution | Prompt Chaining | 86.7% | 80.3% | 48.6% | 32.0% | 0.040 | 77 | 64/68 |
| Parallel Discovery | Parallelization /<br>Collaboration | 71.8% | 69.3% | 54.2% | 47.2% | 0.142 | 241 | 50/68 |
| Reasoned Reconciliation | Parallelization /<br>Collaboration | 36.2% | 35.4% | 24.6% | 26.4% | 0.225 | 408 | 24/68 |
| Hybrid Reconciliation | Parallelization /<br>Collaboration | 86.3% | 84.2% | 70.4% | 62.9–63.2% | 0.199–0.361 | 314 | 55/68 |
| Exact-Edge Reflector | Reflection | 77.6% | 75.4% | 52.1% | 39.6% | 0.153 | 297 | 48/68 |
| Hybrid + Pruning | Reflection | 77.5% | 75.9% | 60.6% | 52.9–53.2% | ≥0.230 | — | 48/68 |
| Hybrid + Evidence Completeness | Reflection | 86.3% | 84.2–84.3% | 70.4–71.1% | 64.2–64.9% | ≥0.273 | — | 55/68 |
| Reflector + Recovery | Reflection | 77.6% | — | — | — | 0.157 | — | 48/68 |
| Reflector + Completeness | Reflection | 77.6% | 75.7–75.9% | 53.5–54.9% | 42.7–43.5% | 0.206 | — | 48/68 |
| BM25 Hybrid | Knowledge Retrieval | 85.6% | 83.4% | 69.7% | 60.1–60.8% | 0.202–0.363 | 297 | 55/68 |
| Dense RAG | Knowledge Retrieval | 86.9% | 84.4% | 69.0% | 60.1% | 0.161 | 361 | 55/68 |
| Lexical–Dense RRF | Knowledge Retrieval | 86.4% | 84.1–84.2% | 69.0–69.7% | 61.8–62.2% | 0.159 | 357 | 54/68 |
