# Handbook plan: phase-to-chapter map

The handbook's permanent shape is the 22 chapters of `REQUIREMENTS.md`. It is filled phase by phase:
when a phase finishes, every chapter it provides evidence for is written or extended, and the
PDF/DOCX/MD are rebuilt (`make handbook`). Chapters without evidence carry a status note, never
invented content.

| Chapter | Written / extended in phases | State after Phase 3 |
|---|---|---|
| 1 Project overview | 1, 2, every phase | Written; capability table updated for Phase 3 |
| 2 System architecture | 1, 2, 3, 5, 9 | Written (design + what exists) |
| 3 Backend engineering | 2, 3 | Written; service layer now implemented |
| 4 Database engineering | 2, 3 | Written; §4.7–4.9 now cover the Phase 3 locking, retries, single-use approvals, outbox claiming and audit chain |
| 5 LLM fundamentals | 4 | Status page |
| 6 Practical LLM engineering | 4 | Status page |
| 7 RAG | 4 | Status page |
| 8 LangChain | 4 (experiments) | Status page |
| 9 LangGraph | 5 | Status page |
| 10 Agentic AI engineering | 5 | Status page |
| 11 Business workflows | 3 | **Written for Phase 3** (all three departments, cross-department, Config A, the ten required tests) |
| 12 Evaluation and benchmarking | 1 (method), 6 (results) | Method written; results pending |
| 13 Reliability | 2, 3, 7 | Partial; §13.10 covers the Phase 3 executor, outbox, reconciler |
| 14 AI safety and security | 2, 3, 5, 7 | Partial; approval and threat-model statuses updated for Phase 3 |
| 15 Frontend | 8 | Status page |
| 16 Technology trade-offs | every phase | Written for what is in use |
| 17 Deployment and DevOps | 2, 9 | Local path written; Docker/CI planned |
| 18 Limitations | every phase | Written |
| 19 Interview preparation (≥ 80) | every phase | 52 + 71 chapter questions = 123 |
| 20 Project explanation | 6, 10 (draft each phase) | Draft |
| 21 Learning roadmap | every phase | Draft |
| 22 Glossary and references | every phase | Written for current terms; links checked |

Phase 4 owes: Chapters 5–8 (LLM fundamentals, practical LLM engineering, RAG, LangChain
experiments) with the measured tokenization and retrieval results; Chapter 6 traced through real
`llm_calls` rows.
