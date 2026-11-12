# Handbook Outline

**Title:** *FlowOps AI — Technical Architecture, Engineering Decisions, Evaluation, Limitations &
Interview Defense Handbook*

**Deliverables:** `FlowOps_AI_Technical_Handbook.md` (source), `.pdf`, `.docx`, with diagrams in
source form in `docs/diagrams/`.

**Status:** outline only (Phase 1). No chapter is written yet.

## Evidence tags

Each section is tagged with what it depends on. A section is not written before its evidence exists.

| Tag | Meaning |
|---|---|
| `[F]` | Foundational: general knowledge, writable any time (with verified references) |
| `[D]` | Design-derived: draftable from the Phase 1 docs; must be revised to match the implementation |
| `[I]` | Needs implementation evidence: real code paths, real tests |
| `[R]` | Needs measured benchmark results; the section says *pending* until they exist |

Every chapter on a concept follows the curriculum sequence: *concept → internal working →
architecture/maths → realistic example → where it appears in FlowOps AI → code walkthrough →
failure cases and limitations → interview questions*.

---

## Part I — The Project

**1. Executive Overview** `[D→I]`
1.1 What FlowOps AI is and is not · 1.2 The business problem (disconnected departments) ·
1.3 Users and roles · 1.4 The three workflows in one page each · 1.5 What makes them
interconnected (shared entities, outbox hand-offs) · 1.6 MVP scope and explicit exclusions ·
1.7 End-to-end example: quote → order → invoice → damaged delivery → refund with approval

**2. Technical Foundations** `[F]`
APIs and REST · backend vs frontend · relational databases · SQL and transactions (ACID,
isolation levels, locks) · ORMs (unit of work, sessions, N+1) · state machines · workflow
orchestration · LLMs (pointer to Part II) · structured outputs · function/tool calling ·
retrieval and context management · agents vs deterministic automation · human-in-the-loop ·
evaluation and observability. Each: definition, why it exists, how it works, example, where in
FlowOps, common misconceptions.

**3. System Architecture** `[D→I]`
High-level and component diagrams · request lifecycle · data flow · workflow execution sequence ·
LLM interaction boundaries · tool execution pipeline · policy enforcement · approval mechanism ·
verification layer · audit logging · per component: responsibility, inputs, outputs,
dependencies, rationale, failure modes.

**4. Workflow Deep Dives** `[I]`
4.1 Sales Operations · 4.2 Customer Support Operations · 4.3 Finance Operations. Each: business
problem, lifecycle, inputs, retrieval, decision-making, tools, rules, DB changes, error cases,
approvals, verification, sequence diagram, worked example traced through real logs.

**5. Cross-Workflow Integration** `[I]`
Shared entities and referential integrity · outbox coordination · eventual consistency ·
partial failures, retries, compensations · two complete traced examples · why this beats three
independent agents.

**6. Database Design** `[D→I]`
ER diagrams · table-by-table rationale · keys, indexes, constraints · transactions and locking ·
migrations · ORM mapping · consistency invariants · relational vs document stores.

**7. AI and Agentic Architecture** `[I]`
What "agent" means here (bounded autonomy) · LLM vs deterministic responsibilities · tool
calling and why · structured-output validation and repair · context retrieval · constrained
planning · tool permissions · what happens on wrong model output · why LLM-for-everything is
poor design · when a state machine suffices and when an LLM adds value.

**8. Technology Stack and Engineering Justification** `[I]`
FastAPI, Pydantic, PostgreSQL (+pgvector, pg_trgm), SQLAlchemy, Alembic, LangGraph, the LLM
adapter, React, TypeScript, Vite, TanStack Query, pytest, Docker, structlog, micromamba/uv. Each:
what, why, problem solved, alternatives, why not those, limitations introduced. No invented
benchmarks.

**9. Reliability and Safety** `[I]`
Idempotency (three levels) · transaction boundaries · concurrency and race conditions · retry
with exponential backoff and jitter · partial failure · compensating actions · approval
enforcement · authorization · prompt injection · untrusted inputs · data leakage · audit
logging. Each failure scenario traced through the actual tests that cover it.

**10. FlowOps-Bench and Evaluation** `[D]` design · `[R]` results
Design and categories · dataset structure · ground truth · held-out design and leakage control ·
pipeline · metric definitions and formulas · comparison methodology · statistical limitations ·
repeated runs · error analysis · why answer quality alone is insufficient · **Results**
(measured only; labelled *pending* until run).

**11. Project Strengths** `[I][R]`
Each claimed strength paired with the test or measurement that demonstrates it. Implemented
strengths are kept separate from design intentions.

**12. Weaknesses, Limitations and Trade-offs** `[I][R]`
Synthetic data · simulated finance and gateway · limited integrations · LLM nondeterminism ·
provider dependency · latency and cost · benchmark coverage and author bias · policy
assumptions · false positives/negatives · approval overhead · DB scaling · monolith limits ·
production security/compliance gaps · evaluation gaps · deployment limits. Each: what, why,
impact, acceptable for MVP?, improvement, trade-off of that improvement.

**13. Alternatives and Architectural Trade-offs** `[D→I]`
Monolith vs microservices · PostgreSQL vs document DB · state machine vs agent framework · one
orchestrator vs multiple agents · LLM vs rules · human approval vs full automation · sync vs
async · direct vs queued execution. Each: context, alternatives, pros/cons, choice, reason,
reconsideration conditions (from the ADRs).

**14. Security and Threat Model** `[I]`
Prompt injection (direct/indirect) · malicious requests · unauthorized refunds · tool-argument
manipulation · privilege escalation · duplicate financial operations · data exposure ·
compromised API keys · poisoned retrieved content. Each: attack path, impact, mitigation (with
test), residual risk.

**15. Deployment and Operations** `[I]`
Local development (micromamba path) · environment variables · Docker · migrations · CI ·
deployment architecture · logging, monitoring, tracing · error handling · backup and recovery.
Local MVP deployment kept strictly separate from what production would need.

**16. Interview Defense Handbook** `[I][R]`
≥60 questions in 12 groups (overview, architecture, backend/API, database, LLM/agents, tool
calling, orchestration, evaluation, reliability/distributed systems, security/approval,
performance/scalability, limitations/future). Each: question, answer, reasoning,
FlowOps-specific example citing real code, likely follow-up, defensible response. Includes all
challenge questions listed in the specification.

**17. How to Explain the Project** `[I][R]`
30-second, 1-minute, 3-minute, 5-minute versions · full workflow walkthrough · the engineering
contribution stated precisely · truthful limitations · **what not to claim**.

**18. Learning and Revision Roadmap** `[F][I]`
Topic dependency map (below) · per topic: what to understand, why, which module demonstrates
it, questions to answer, experiment to run, self-check · status tracker separating *studied*,
*implemented in FlowOps*, *tested experimentally*, *future extension*.

**19. Glossary and Quick Revision** `[F]`

**20. References and Further Learning** `[F]`
Official documentation · database documentation · engineering papers · LLM agent and tool-use
research · evaluation and reliability research · security references (e.g. OWASP Top 10 for
LLM Applications). **Every link is verified before inclusion.** Official docs, papers and
secondary tutorials are kept in separate lists.

## Part II — LLM and Agentic AI Curriculum

**21. Language, Tokens and Embeddings** `[F]` + experiment `[I]`
NLP foundations · tokenization (BPE, WordPiece, SentencePiece) · vocabulary and token ids ·
word/token/sentence embeddings · vector representations and cosine similarity. Experiment:
tokenize FlowOps requests (₹ amounts, invoice numbers, Hindi-English mixing) and observe token
counts.

**22. The Transformer, Piece by Piece** `[F]` + toy experiment
Self-attention · Q, K, V projections · scaled dot-product attention
$\text{softmax}(QK^\top/\sqrt{d_k})V$ and why $\sqrt{d_k}$ · causal masking · multi-head
attention · positional encodings (sinusoidal, learned, RoPE) · feed-forward blocks · residual
connections · layer normalization (pre-LN vs post-LN) · how the pieces stack. Toy NumPy
attention over a 5-token example.

**23. How LLMs Are Trained** `[F]`
Encoder-only, decoder-only, encoder-decoder · autoregressive next-token prediction and the
cross-entropy objective · pretraining · instruction tuning · supervised fine-tuning ·
alignment concepts (RLHF, preference optimization) at the level needed to reason about
model behaviour.

**24. Inference, Decoding and Model Limits** `[F]`
Context windows · KV cache · greedy, sampling, temperature, top-p (and why some current APIs no
longer expose sampling parameters, so determinism cannot be assumed) · hallucination: causes
and mitigations · **step-by-step walkthrough: a FlowOps request → tokens → embeddings →
transformer layers → logits → sampled tokens → validated JSON**.

**25. Practical LLM Engineering** `[I]`
Prompt structure and instruction hierarchy · few-shot prompting · structured output and JSON
Schema validation · function/tool calling · context engineering · model selection · token
counting and cost estimation · latency measurement · retries · provider abstraction and
fallbacks · output validation · hallucination mitigation. Each mapped to `llm/` and `agents/`.

**26. Retrieval-Augmented Generation** `[I][R]`
Ingestion · chunking strategies · embedding models · vector similarity · vector DB concepts ·
full-text vs semantic vs hybrid retrieval (RRF) · metadata filtering · reranking · context
construction · grounded generation and citation · structured DB retrieval vs unstructured
retrieval · retrieval metrics with FlowOps measurements.

**27. LangChain in Practice** `[I]` (experiments)
Chat models · prompt templates · output parsers and structured output · tools and tool binding
· Runnables and composition · retrievers, loaders, splitters, embeddings · integration with
LangGraph · when LangChain helps vs when a direct SDK call is simpler. Current APIs only,
version-pinned.

**28. LangGraph in Depth** `[I]`
StateGraph · state schemas and reducers · nodes, edges, conditional edges · compilation · cycles
· checkpointing and persistence · interrupts and human-in-the-loop · resuming · retries and
errors · subgraphs · tracing. Every node, edge and failure path of the FlowOps graph explained ·
comparison: hand-written state machine vs LangChain chains vs LangGraph.

**29. Agents and Agent Architecture** `[F][I]`
Agent vs chatbot vs automation · ReAct · planning and decomposition · tool selection and
execution · agent state · short/long-term memory · context management · reflection and
verification · single- vs multi-agent · communication, delegation, termination, recovery ·
bounded autonomy · why three workflows do not require three autonomous agents (evaluated, not
asserted).

**30. Evaluating LLMs and Agents** `[I][R]`
Offline vs online · golden datasets · held-out evaluation · LLM-as-judge and its limitations ·
human evaluation · deterministic evaluation · tool-call and trajectory evaluation · RAG
evaluation · hallucination evaluation · regression testing · repeated-run consistency (pass^k)
· error categorization. All tied to FlowOps-Bench.

**31. LLM Safety and Security** `[I]`
Direct and indirect prompt injection · jailbreaks · malicious retrieved documents · tool
argument manipulation · unauthorized tool execution · excessive agency · sensitive data leakage
· insecure output handling · privilege escalation · resource exhaustion and runaway tool loops ·
defense in depth: model-level guardrails vs backend-enforced controls.

**32. Extension Path (beyond the MVP)** `[F]`
Fine-tuning vs RAG · SFT · LoRA and QLoRA · quantization · open-weight model deployment ·
inference optimization and serving · MCP · external integrations · multi-agent coordination ·
production monitoring. Clearly marked: studied, not implemented, with one possible exception:
a LoRA/QLoRA fine-tune of the `understand` step on Kaggle GPUs, a post-MVP `STRETCH`
experiment trained only on dev-family scenarios (leakage control, `06` §6).

**33. LLM and Agentic AI Technical Interview Preparation** `[F][I]`
≥40 additional questions with detailed answers and follow-ups, focused on Part II topics.

## Appendices
A. Setup and command reference · B. Metric formula sheet · C. API reference (generated from
OpenAPI) · D. Scenario schema reference

---

## Topic dependency map (draft; finalized in Chapter 18)

```mermaid
flowchart LR
  T1["Tokens and embeddings (21)"] --> T2["Transformer (22)"]
  T2 --> T3["Training (23)"]
  T2 --> T4["Inference and decoding (24)"]
  T4 --> T5["Practical LLM engineering (25)"]
  T1 --> T6["RAG (26)"]
  T5 --> T6
  B1["APIs, databases, transactions (2)"] --> B2["State machines and orchestration (2, 28)"]
  T5 --> T7["LangChain (27)"]
  T7 --> T8["LangGraph (28)"]
  B2 --> T8
  T8 --> T9["Agents (29)"]
  T6 --> T9
  T9 --> T10["Evaluation (30)"]
  T9 --> T11["Safety and security (31)"]
  T10 --> P["FlowOps-Bench (10)"]
  T11 --> P2["Threat model (14)"]
  T3 --> T12["Extension path (32)"]
```

## Build pipeline (decided in Phase 9)

Markdown source → diagrams rendered from Mermaid to SVG/PNG → (a) HTML with KaTeX for formulas →
PDF via headless Chromium (`page.pdf()`), with running header/footer, page numbers and TOC;
(b) DOCX via pandoc with a reference document for styles, diagrams embedded as PNG. Checks before
release: every diagram renders, no clipped tables (rendered pages inspected visually), no empty
sections, all links resolve.
