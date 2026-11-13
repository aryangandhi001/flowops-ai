# How to read this handbook

This handbook is written alongside the code, **phase by phase**. When a phase is finished,
every chapter that phase provides evidence for is written or extended in full detail, and the
PDF, DOCX and Markdown are rebuilt. A chapter whose evidence does not exist yet does not contain
invented content. It contains a status box that says what the chapter will cover, which phase
supplies the evidence, and what (if anything) already exists.

**Edition of this build:** Phases 1 (architecture), 2 (backend and database foundation) and 3
(deterministic business workflows and Config A) are complete: 737 automated tests pass against
real PostgreSQL. No LLM is integrated yet, no benchmark has been run, and there is no frontend. Every statement below is meant to be true
of the repository at the commit this edition was built from.

## The four implementation statuses

Every component, feature and claim carries one of four statuses. They are not decoration: a
reader (or interviewer) must always be able to tell what exists from what is intended.

| Status | Meaning | Evidence required |
|---|---|---|
| **Implemented** | The code exists in the repository | A file path you can open |
| **Tested** | Implemented, *and* an automated test exercises it and passes | A test name in Appendix D that passes in `make check` |
| **Partially implemented** | Code exists but is incomplete, or a path is untested; the gap is stated | File path + the stated gap |
| **Planned** | Designed (usually in `docs/architecture/`) but no code exists | A design reference only |

In this edition nearly everything Implemented is also Tested, because Phase 2's gate required a
passing test for every constraint and endpoint. "Implemented · Tested" is written together where
both apply.

The architecture documents use five finer labels (`DESIGNED`, `PARTIAL`, `IMPLEMENTED`,
`PLANNED`, `STRETCH`). They map onto the handbook statuses as follows: `DESIGNED` and `PLANNED`
are **Planned**; `PARTIAL` is **Partially implemented**; `IMPLEMENTED` (code plus passing tests)
is **Implemented · Tested**; `STRETCH` is **Planned**, and is additionally never part of the
MVP claim.

## What is where

| Part | Content |
|---|---|
| Chapters 1–4 | The project, its architecture, the backend and the database: **written for Phases 1–2** |
| Chapters 5–10 | LLM fundamentals, practical LLM engineering, RAG, LangChain, LangGraph, agentic AI: concept chapters, written when the phase that uses them (4–5) is built |
| Chapter 11 | The three business workflows and Config A: **written for Phase 3** |
| Chapters 12–14 | Evaluation, reliability, security: methodology and the parts that exist are written now; results and the rest follow Phases 3–7 |
| Chapter 15 | Frontend: Phase 8 |
| Chapters 16–18 | Technology choices, deployment, limitations: written for what exists, extended each phase |
| Chapters 19–22 | Interview preparation, project explanation, learning roadmap, glossary and references: grow every phase |
| Appendices A–F | The complete architecture documents, all ADRs, a database catalog generated from the live schema, a test inventory generated from the test suite, the development log, and the phase-to-chapter plan |

The appendices are deliberately complete. The chapters explain and teach; the appendices are
the reference you look things up in.

## Conventions

- File paths are relative to the repository root, e.g. `backend/app/core/money.py`. A function is
  written `module.function`, e.g. `security.decode_access_token`.
- Code snippets are copied from the repository at build time by hand and checked against it in
  the QA pass. They are excerpts: an ellipsis (`...`) marks omitted lines.
- `01`–`08` refer to the architecture documents in `docs/architecture/` (Appendix A);
  `ADR-00NN` to the decision records (Appendix B).
- Money is Indian rupees (₹, `INR`) with two decimal places. All data is synthetic.
- "The owner" is the person this project is built for and with.
