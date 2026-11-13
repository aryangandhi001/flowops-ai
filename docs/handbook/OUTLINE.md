# Handbook plan: phase-to-chapter map

The handbook's permanent shape is the 22 chapters of `REQUIREMENTS.md`. It is filled phase by phase:
when a phase finishes, every chapter it provides evidence for is written or extended, and the
PDF/DOCX/MD are rebuilt (`make handbook`). Chapters without evidence carry a status note, never
invented content.

| Chapter | Written / extended in phases | State after Phase 2 |
|---|---|---|
| 1 Project overview | 1, 2, every phase | Written |
| 2 System architecture | 1, 2, 3, 5, 9 | Written (design + what exists) |
| 3 Backend engineering | 2, 3 | Written for Phase 2 |
| 4 Database engineering | 2, 3 | Written for Phase 2 |
| 5 LLM fundamentals | 4 | Status page |
| 6 Practical LLM engineering | 4 | Status page |
| 7 RAG | 4 | Status page |
| 8 LangChain | 4 (experiments) | Status page |
| 9 LangGraph | 5 | Status page |
| 10 Agentic AI engineering | 5 | Status page |
| 11 Business workflows | 3 | Foundation + designed state machines |
| 12 Evaluation and benchmarking | 1 (method), 6 (results) | Method written; results pending |
| 13 Reliability | 2, 3, 7 | Partial |
| 14 AI safety and security | 2, 3, 5, 7 | Partial; threat model with statuses |
| 15 Frontend | 8 | Status page |
| 16 Technology trade-offs | every phase | Written for what is in use |
| 17 Deployment and DevOps | 2, 9 | Local path written; Docker/CI planned |
| 18 Limitations | every phase | Written |
| 19 Interview preparation (≥ 80) | every phase | 40 + 60 chapter questions |
| 20 Project explanation | 6, 10 (draft each phase) | Draft |
| 21 Learning roadmap | every phase | Draft |
| 22 Glossary and references | every phase | Written for current terms; links checked |

Phase 3 owes: Chapter 11 in full; Chapters 3, 4, 13, 14 extended (services, executor, policy
engine, approvals, audit chain, outbox, concurrency tests); new interview questions.
