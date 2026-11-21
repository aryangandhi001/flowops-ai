# How to read this handbook

This handbook is written alongside the code, **phase by phase**. When a phase is finished,
every chapter that phase provides evidence for is written or extended in full detail, and the
PDF, DOCX and Markdown are rebuilt. A chapter whose evidence does not exist yet does not contain
invented content. It contains a status box that says what the chapter will cover, which phase
supplies the evidence, and what (if anything) already exists.

**Edition of this build:** Phases 1–6 of 10 are complete: architecture, backend and database,
deterministic workflows with Config A, the LLM layer with retrieval, Config C on LangGraph and
the Config B baseline, FlowOps-Bench, and the Phase 7 hardening. 1,130 backend tests pass against real PostgreSQL, plus 17 dashboard tests. On
the 121 held-out scenarios (B and C on the local `qwen2.5:3b`): **C 87.6 %, A 76.9 %, B 23.4 %**
(Chapter 12 §12.15). Phase 8 added the React dashboard (Chapter 15); Phase 9 added Docker images, docker compose and GitHub Actions CI, all green on a private repository (Chapter 17). Every statement
below is meant to be true of the repository at the commit this edition was built from.

## Three volumes, and what to read first

This volume is long because it keeps every detail. You are not meant to read it straight through.

| Volume | Use |
|---|---|
| **FlowOps AI — Start Here** (`FlowOps_AI_Start_Here.pdf`, ~20 pages) | Read first: the project on one page, the twelve ideas that matter most, the numbers to know, the top interview questions, reading paths, and the list of must-know sections |
| **FlowOps AI — Technical Handbook** (this volume) | The 22 chapters |
| **FlowOps AI — Reference Volume** (`FlowOps_AI_Reference.pdf`) | Appendices A–F. Chapters cite them by letter |

Every numbered section carries a reading priority, in its heading and in the table of contents:
**★ must know**, **☆ good to know**, **▫ reference** (look up when needed). The priorities are kept
in `docs/handbook/priorities.txt`; the build refuses a numbered section without one.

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
| Chapters 1–4 | The project, its architecture, the backend and the database: **written for Phases 1–3** |
| Chapters 5–8 | LLM fundamentals, practical LLM engineering, RAG, LangChain: **written for Phase 4** |
| Chapters 9–10 | LangGraph and agentic AI: **written for Phase 5** |
| Chapter 11 | The three business workflows and Config A: **written for Phase 3** |
| Chapters 12–14 | Evaluation, reliability, security: **written through Phase 7** |
| Chapter 15 | Frontend: **written for Phase 8** |
| Chapters 16–18 | Technology choices, deployment, limitations: written for what exists, extended each phase |
| Chapters 19–22 | Interview preparation, project explanation, learning roadmap, glossary and references: grow every phase |
| Appendices A–F (Reference Volume) | The complete architecture documents, all ADRs, a database catalog generated from the live schema, a test inventory generated from the test suite, the development log, and the phase-to-chapter plan |

The appendices are deliberately complete and live in their own volume. The chapters explain and
teach; the appendices are the reference you look things up in.

## Conventions

- File paths are relative to the repository root, e.g. `backend/app/core/money.py`. A function is
  written `module.function`, e.g. `security.decode_access_token`.
- Code snippets are copied from the repository at build time by hand and checked against it in
  the QA pass. They are excerpts: an ellipsis (`...`) marks omitted lines.
- `01`–`08` refer to the architecture documents in `docs/architecture/` (Appendix A);
  `ADR-00NN` to the decision records (Appendix B).
- Money is Indian rupees (₹, `INR`) with two decimal places. All data is synthetic.
- "The owner" is the person this project is built for and with.
