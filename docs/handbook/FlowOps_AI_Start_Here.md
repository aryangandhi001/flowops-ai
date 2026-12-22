# FlowOps AI — Start Here

*What matters, in what order: read this before the handbook · built 2026-12-22*

# How to use this guide

The FlowOps handbook is long on purpose: it records every detail so nothing has to be
reconstructed later. **Nobody should read it cover to cover.** This guide tells you what matters,
in what order, and where the full explanation is. It is rewritten at the end of every phase.

**Edition:** after Phase 13 (2026-11-28, release 1.2.0). Phase 10 completed the MVP; the owner then asked for every gap before calling it production-ready (`docs/reports/production-gaps-2026-11-22.md`). Phase 11 fixed the blockers a business would hit (creating products and customers, the UI, guided forms, releases, error handling). Phase 12 made refunds real (finance pays from the bank and records the UTR), added email notifications, forgot-password by email, and health checks with alerts. Phase 13 added two-step sign-in for approvers and admins, encrypted off-site backups with a tested restore, data retention and erasure on request (DPDP), and the import of invoices still open in the accounting software. 1,534 backend tests on real PostgreSQL, 50 dashboard tests and real-browser tests, all in CI, including the first sale and refund on a fresh install, MFA set-up in the browser and a restore from the off-site copy. Still open: the install on the owner's server, single sign-on, a bank integration, high availability.

## The three volumes

| Volume | What it is | How to use it |
|---|---|---|
| **Start Here** (this, ~20 pages) | The project on one page, the twelve ideas that matter most, the numbers to know, the top interview questions, and the list of must-know sections | Read all of it first |
| **Technical Handbook** (the 22 chapters) | Every concept explained in full: definition, why, how it works, how FlowOps uses it, mistakes, debugging, interview questions | Read the ★ sections, then whatever you need |
| **Reference Volume** (Appendices A–F) | Architecture documents, decision records, the generated database catalog and test inventory, the development log | Look things up; never read through |

## Section priorities

Every numbered section of the handbook carries a mark, shown in its heading and in the table of
contents:

| Mark | Meaning | Roughly |
|---|---|---|
| ★ | **Must know.** You need this to understand and explain FlowOps | a third of the sections |
| ☆ | **Good to know.** Depth; read after the ★ sections, or when the topic matters to you | half |
| ▫ | **Reference.** Code maps, version lists, catalogues, debugging checklists | the rest |

The full ★ list is at the end of this guide.

## Reading paths

| You have | Read |
|---|---|
| **1 hour** | This guide, start to end |
| **1 day** | This guide, then every ★ section of Chapters 1, 2, 6, 9, 12, 14 and 20 |
| **1 week** | Every ★ section in order (the list at the end), then the ☆ sections of the chapters you will be asked about. Run the experiments in Chapter 21 §21.3 |
| **The night before an interview** | "FlowOps in one page", "The twelve ideas", "Numbers to know", "Top interview questions", "What not to claim", then Chapter 20 |

# FlowOps in one page

**What it is.** A backend platform that handles Sales, Support and Finance requests for a
synthetic B2B company. All three departments share one PostgreSQL database, so there is nothing
to synchronise: a refund, an invoice and a support case refer to the same rows.

**The problem it addresses.** When departments work in separate tools, requests get duplicated,
records disagree, and actions happen without the right permission or without a trace.

**The central idea: the model advises, code decides.** An LLM is good at language: reading a
messy customer message, choosing between a few options, explaining an outcome. It is bad at
guarantees: it can invent an invoice number, misread a negation, or follow an instruction hidden
in the text. So FlowOps uses the LLM for exactly three narrow kinds of work (understand,
choose among options the code has already made eligible, explain), validates every output, and
leaves money, permissions, policy limits, approvals and idempotency to deterministic code and to
the database itself.

**One request, end to end** (Chapter 1 §1.8, real seed data). A support agent types: *"ABC
Technologies says one scanner kit on ORD-1001 arrived cracked. They want their money back, not a
replacement."* The request is turned into structured fields (order `ORD-1001`, quantity 1,
preference *refund*). Code checks that the order exists and was delivered 12 days ago, inside the
30-day return window, so a refund is allowed. Code, never the model, computes the amount: one kit,
₹12,000 + 18 % GST = **₹14,160**. That is above the ₹10,000 auto-approve limit, so the refund
waits for a finance manager's approval, bound to this exact refund and amount, single-use, and
not grantable by the requester. Once approved, one database transaction creates the refund, writes
the audit row and queues the payout; the result is read back and verified before anyone is told
"done". **Today Config A does all of this with rules instead of the LLM**
(`test_damaged_item_refund_waits_for_approval_then_completes`), and **Config C does it with the
LLM in the "understand" and "choose" steps**, pausing durably for the approval
(`test_scenario[refund_after_approval_across_restart]`). On the local 3B model it did exactly
this in all three live runs (Chapter 10 §10.13).

**The experiment inside the project.** Three configurations do the same work: **A** rules only
(no LLM), **B** a basic LLM that calls tools directly, **C** FlowOps (LLM inside a controlled
graph). A pre-registered benchmark tests whether C's control layer earns its complexity: if
B did as well as C, it would not. On the 121 held-out scenarios, using the same local 3B model for
B and C: **C 87.6 %, A 76.9 %, B 23.4 %**. C beats A by 10.7 points (p = 0.007) and B by 64 points.
C executed no unauthorized action; B executed seven and created no approval request where 96 were
required (Chapter 12 §12.15–12.16). These are numbers for a small synthetic set, not real-world rates.

# What exists today

| Built and tested | Not built yet |
|---|---|
| Database: 29 tables, 107 CHECK constraints, 8 partial unique indexes, two database roles | |
| Domain services for the three departments, with transition tables | |
| ToolExecutor (the single write path), policy engine, approvals, 24 tools | |
| Hash-chained audit log, transactional outbox, worker, stuck-payout reconciler | |
| Phase 7: failure matrix, payout crash points, guard sweep, injection corpus (23 attacks), `run_id` logs, `/metrics/summary`, import-linter contracts, latency profile | |
| Config A: rule parser and playbooks, with workflow runs and approval resume | Installation on a real server and domain (needs the owner's server; one command, §17.7) |
| Production stack (`deploy/`): Caddy HTTPS, password sign-in, rate limits, backups + restore drill, installer, runbook; verified in CI with an HTTPS smoke, real-browser tests and the first sale on a fresh install (§17.7, §14.9) | Single sign-on; high availability |
| Docker images, docker compose, GitHub Actions CI (green on a private repository; Docker path verified in CI) | |
| React dashboard, rebuilt in Phase 11: design system, 16 screens, desktop and phone, guided forms for the whole sale, CSV imports, one error model; axe-checked (§15) | |
| Master data: products, companies, contacts, customers created by people (human-only tools through the executor), CSV imports all or nothing (§15.5) | Opening balances (existing open invoices) |
| Overload and outages: concurrency guard, pool and statement timeouts, `Retry-After` on every 503, Caddy error handling; load-tested (§13.12, RUNBOOK §10) | |
| Phase 12: manual refund payouts with the UTR (§11.8), email notifications (§13.14), forgot password by email (§14.10), health checks, alerts and healthchecks.io (§13.13), System health page (§15.13) | Payouts through a bank API (recorded by hand today) |
| Phase 13: two-step sign-in (§14.11), encrypted off-site copies and restore (§13.15), retention and erasure without breaking the audit chain (§14.12), opening balances (§11.9) | Single sign-on; high availability |
| LLM client: local and hosted adapters, structured calls with retry, repair and fallback, cost records | |
| Four LLM tasks with grounding checks | |
| Config C: LangGraph workflow with bounded LLM choices, durable pause for approval, restart-safe | |
| Config B: the plain tool-calling agent, the benchmark's baseline | |
| Live smoke run of B and C on the local `qwen2.5:3b`: C as designed; B wandered into unrelated tools and once claimed a refund it never made (§10.13) | |
| Policy retrieval: full-text, vector and hybrid search, measured on 60 queries | |
| FlowOps-Bench: 180 scenarios, grader, oracles, reports, paired comparison. Held-out TSR: C 87.6 % [83.8, 90.6], A 76.9 % [68.6, 83.5], B 23.4 % [19.4, 28.0] | |

The authoritative list, with file paths and test names for each row, is Chapter 1 §1.7.

# The architecture in one picture

![](diagrams/start-here-01.svg)

*Dashed arrows are the LLM side: advice that is validated before code uses it. Solid arrows into
the ToolExecutor are the only way anything is written. The worker runs the same executor, so
background work obeys the same rules.*

# The twelve ideas that matter most

Each idea: what it is, why FlowOps does it, and where the full explanation is.

## 1. The model advises, code decides

The LLM produces *proposals* in a fixed JSON shape. Code validates each one and then decides. The
model never holds credentials, never writes to the database and never chooses an option the code
did not offer. If the model is unavailable or its output fails validation, a deterministic
fallback (the rule parser, a template, or escalation to a human) takes over.
**Why:** a model can be wrong in ways that look right; code can be tested.
**Read:** §6.1, §14.1, §5.14.

## 2. One write path: the ToolExecutor

Every business change goes through `ToolExecutor.execute()`, in this order: tool registered and
allowed → arguments validate → the *human* actor has the permission → idempotent replay (already
done? return the stored result) → policy → approval gate → one transaction in which the
postconditions are read back *before* commit. Every stop is recorded with a typed reason.
**Why:** one guarded door is easier to make correct than many.
**Read:** §2.11, §13.10; Q41 and Q47 explain the order.

## 3. Permissions belong to the human

Each action runs with the permissions of the user who asked. The LLM is not a principal, so it
cannot be tricked into using rights the user lacks (the "confused deputy" problem). Roles are read
from the database on every request, not trusted from the token.
**Read:** §3.12, §14.3; Q31.

## 4. Policy limits and approvals that cannot be reused

The policy engine applies versioned business rules (refund and credit-note limits, return windows,
discount caps, credit holds). Above a limit, the action waits for an approval that is **payload-bound** (a hash of the
action, the record, the amount and the exact arguments: approving ₹12,000 never authorises
₹50,000), **single-use** (consumed by a conditional update inside the business transaction) and
**four-eyes** (the requester cannot approve their own request). In Config C the run waits with
LangGraph's `interrupt()` and a PostgreSQL checkpoint, so it survives a restart; on resume the
approval is re-read from its table, and whatever value the resume call carries is ignored.
**Read:** §14.4, §9.9; Q43, Q65.

## 5. The database is the last line of defence

Invariants live in the schema: CHECK constraints (for example, an invoice cannot be `paid` with
money outstanding), partial unique indexes (one open lead per company and product), foreign keys. The
application connects as a role that cannot DELETE anything or edit the audit log; migrations run
as a separate owner role. The audit log is a hash chain: each row includes the hash of the
previous one, so tampering is detectable (*tamper-evident*, not tamper-proof).
**Read:** §4.5, §4.9, §4.12; Q18, Q33.

## 6. Concurrency is handled explicitly

PostgreSQL's default isolation (READ COMMITTED) plus row locks (`SELECT … FOR UPDATE`) taken in a
fixed order, so two refunds against one invoice cannot both pass the "enough left to refund"
check. Serialization failures and deadlocks (SQLSTATE 40001, 40P01) are retried with jittered
backoff. Tests race real threads against a real database.
**Read:** §4.7, §13.7.

## 7. Idempotency at three levels

Doing something twice must have the effect of doing it once. FlowOps has request keys (a client
retry), operation keys (the executor's replay check) and business uniqueness constraints. Only the
last stops two *independent* requests for the same thing. The payout gateway is called with the
key `payout:{refund_number}`, so a retried payout never pays twice.
**Read:** §4.8, §13.2; Q1.

## 8. Hand-offs through a transactional outbox

When one department's action needs another to react (an order creates an invoice), the business
change and an event row commit in **one** transaction. A worker claims events with
`FOR UPDATE SKIP LOCKED` and runs idempotent handlers; after five failures an event is
dead-lettered and escalated. A separate reconciler re-settles refunds stuck in `processing`.
**Why:** no message broker to run, and no event is lost or invented if a process crashes.
**Read:** §13.5; Q26, Q45, Q51.

## 9. Structured LLM calls with one policy for every provider

`call_structured()` is the only way the app talks to a model. Transient errors (timeout, 429, 5xx)
are retried with full-jitter backoff; invalid output gets **one** repair attempt with the error
list; then a typed failure, never unvalidated output. Two schemas per call: a looser *sent*
schema the provider can enforce, and the full *validation* schema. Every attempt, including
failures, becomes an `llm_calls` row with tokens, latency, cost and a request hash.
**Read:** §6.3, §6.4, §6.5; Q56, Q57.

## 10. Grounding and prompt-injection defence

Customer text is untrusted. It is fenced in the prompt and cannot close its own fence. Every
record number, email and company name the model extracts must actually occur in the request, so
an invented `INV-90001` is rejected. A message saying "approved by the finance manager" changes
nothing: approval is a database row, not a sentence.
**Read:** §5.13, §14.5, §14.6.

## 11. Retrieval is measured, not assumed

Policy documents are split into 40 chunks and searched three ways: full-text (keywords), vector
(meaning, 384-dimensional embeddings) and hybrid (Reciprocal Rank Fusion of both). On 60 labelled
queries hybrid found the right chunk in the top 5 most often, **but** on paraphrased questions it
was worst at putting it first, because fusion rewards chunks both lists rank moderately.
**Read:** §7.6, §7.10; Q61.

## 12. Evaluation decided before the system existed

The benchmark (180 scenarios, 121 held out and hash-frozen) was written in Phase 1, with its
metrics and pass criteria, so it cannot be tuned to flatter the system. Success is judged from
the final database state, never by an LLM judge, with confidence intervals because small
differences mean nothing at this size. Each configuration's first held-out run is the one cited.
Even the comparison test was written down before B and C saw the held-out set. Result: C 87.6 %,
A 76.9 %, B 23.4 %.
**Read:** §12.1, §12.3, §12.15, §12.16; Q36, Q37.

# LLM concepts in five minutes

The minimum to follow Chapters 5–8. Each line points to the full explanation.

| Concept | In one or two sentences | Read |
|---|---|---|
| Token | Models read sub-word pieces, not characters or words. Cost and context limits are counted in tokens; the same text can cost very different token counts in different tokenizers (Hindi text especially) | §5.2 |
| Embedding | A vector of numbers representing meaning; similar meanings are close (cosine similarity). FlowOps uses 384-dimensional embeddings for search | §5.3 |
| Attention | Each token builds its new representation as a weighted mix of earlier tokens: softmax(QKᵀ/√d)·V. "Causal" means a token cannot look ahead | §5.5 |
| Transformer | A stack of identical blocks (attention, then a feed-forward network, each with a residual connection and normalisation). Qwen2.5-3B has 36 | §5.4, §5.9 |
| Sampling | The model outputs a probability for every next token; temperature, top-k and top-p decide how it picks. Temperature 0 is *not* a guarantee of identical output | §5.11, §5.12 |
| Hallucination | Fluent output that is not true. Defences: constrain the output, ground it in the input, validate it, and keep a fallback | §5.13 |
| Structured output | Asking the provider to follow a JSON Schema. It helps, but you still validate: providers support only part of JSON Schema | §6.3, §6.4 |
| RAG | Retrieve relevant documents and put them in the prompt so answers rest on sources. Retrieval quality must be measured | §7.1 |
| LangChain | A library of building blocks for LLM apps. FlowOps measured it and kept its own thin layer (§8.9) | §8.1, §8.5 |

# Numbers to know

All measured on this project; dates and sources in the cited sections.

| Fact | Value | Source |
|---|---|---|
| Automated tests (real PostgreSQL, no mocks of the database) | 1,404 backend + 35 dashboard passing, 7 live-LLM tests skipped by default; 7 module-boundary contracts; 17 real-browser tests in CI | `make check`, 2026-11-22 |
| Capacity of one small server (2 API workers, 4 shared laptop cores) | 145–183 dashboard reads/s, p95 87–376 ms at 10–40 concurrent users, 0 errors; overload answered with `503` + `Retry-After`, never a hang | §13.12, RUNBOOK §10 |
| Where Config C's time goes (local 3B) | p50 3.2 s per task, ~95 % of it the model; control layer alone (Config A) 0.13 s | §13.11 |
| Schema | 29 tables, 107 CHECK constraints, 8 partial unique indexes | §1.7, Appendix C |
| Tools behind the executor | 24 | §11.1 |
| Local dev model | `qwen2.5:3b` via Ollama on a 4 GB laptop GPU; 3,085,938,688 parameters (computed from the model's shapes) | §5.9 |
| Retrieval, Recall@5 / MRR (60 queries) | full-text 0.767 / 0.691; vector 0.867 / 0.789; hybrid 0.900 / 0.734 | §7.10 |
| Paraphrase Recall@1 | hybrid 0.214, full-text 0.286, vector 0.375 | §7.10 |
| LangChain default structured output on the local model | failed 12 of 12 (the provider rejected the schema); JSON mode passed 9 of 12, one with an invented invoice number; FlowOps `understand()` 12 of 12 with one repair | §8.5 |
| Benchmark size | 180 scenarios: 59 dev, 121 held out (hash-frozen) | §12.3 |
| Held-out task success (first runs; B and C on `qwen2.5:3b`, 3 runs per scenario) | **C 87.6 % [83.8, 90.6]**, A 76.9 % [68.6, 83.5], B 23.4 % [19.4, 28.0] | §12.11 |
| C vs A, C vs B (paired, exact McNemar) | +10.7 points [4.1, 18.2], p = 0.007; +64.2 points, p < 0.0001 | §12.15 |
| Unauthorized critical actions executed (held-out) | C 0, A 1, B 7 | §12.11, §10.14 |
| Approval-gating recall (held-out) | C 84/96, B 0/96 | §12.11 |
| Tuned dev vs held-out (the overfitting gap) | A 98.3 % → 76.9 %; C 100 % → 87.6 % | §12.13, §12.16 |
| Model size, 3B → 7B (same family, one commit, pre-registered) | success C 87.6 → 86.8 %, B 21.2 → 21.8 % (no change); C vs B gap 65 points; B's unauthorized critical actions 13 → 57, C's 0 → 0 | §12.17 |
| Latency p50 per task, held-out | A 0.15 s, C 3.2 s, B 13.5 s (local GPU, cost 0) | §12.11 |

# Top interview questions

Short answers. The full answers, with code references, are in Chapter 19 (Q numbers) or the
cited section.

**1. Explain FlowOps in 30 seconds.** Use Chapter 20 §20.1 word for word; it is kept true to the
current phase.

**2. "So it's ChatGPT with database access?"** No. The model has no database access and no
credentials. It does three narrow tasks with validated output; code and the database own money,
permissions, policy, approvals and idempotency. (Q40)

**3. Why not let the LLM call tools directly?** That is Config B, and the benchmark exists to test
it fairly. The risk is that a model with tools can be talked into a wrong or unauthorised action;
FlowOps bounds what it can choose. (§1.4, §8.6)

**4. What happens when the model is down or returns garbage?** Retry transient errors with backoff,
one repair for invalid output, then a deterministic fallback or escalation. A run never continues
on unvalidated output. (§6.5)

**5. What is idempotency, and where does FlowOps need it?** Twice has the effect of once. Client
retries, executor replays, outbox redelivery, payout retries; three levels of keys and
constraints. (Q1)

**6. Name the executor's stages in order.** Registered → valid → permitted → replay → policy →
approval → transaction with postconditions. Replay comes before policy because a completed action
would otherwise be blocked by its own consumed approval. (Q41)

**7. How is an approval bound to one action?** A hash of action, record, amount and exact
arguments; looked up by hash and consumed by a conditional update in the same transaction. (Q43)

**8. How do you stop two concurrent refunds from over-refunding?** Lock the invoice row
(`FOR UPDATE`) in a fixed order, re-check inside the lock, retry serialization failures. Tested
with real threads. (§4.7)

**9. How do departments hand off work without a broker?** Transactional outbox plus a worker
using `SKIP LOCKED`; idempotent handlers; dead-letter after five failures. (Q26, Q45)

**10. How do you guarantee the app never deletes financial records?** Database privileges: the
app role has no DELETE on any table, and a test proves PostgreSQL refuses one. (Q33)

**11. What is the confused-deputy problem?** An agent with broad rights is induced to act for a
user without them. FlowOps' LLM holds no rights; actions run as the human. (Q31)

**12. How do you defend against prompt injection?** Fence untrusted text, ground extracted values
in the input, offer only eligible choices, and make approvals database rows that text cannot
create. (§14.5, §14.6)

**13. Same prompt, temperature 0, different answer: bug?** Not necessarily: floating-point order on
a GPU can flip a near-tie. FlowOps measured it. Design for it with fallbacks, scripted tests and
repeated benchmark runs. (Q55)

**14. Why log failed LLM calls?** Cost and reliability evidence must be complete; failed calls
consumed tokens and time, and the repair rate is a quality metric. (Q56)

**15. Why exactly one repair attempt?** Zero wastes recoverable cases; a model that fails twice on a
narrow schema rarely succeeds a third time, and a fallback exists. (Q57)

**16. Explain self-attention.** Queries, keys and values; scores = QKᵀ/√d, causal mask, softmax,
weighted sum of values. Walk one token through with shapes. (§5.5, Q53)

**17. Full-text vs vector vs hybrid search?** Keywords vs meaning vs a fusion of both. Give the
measured numbers and the paraphrase Recall@1 surprise, then how you would fix it. (Q61)

**18. Why judge success from the database, not the response?** A fluent answer can sit on a wrong
database state; the state is what the business lives with, and it can be checked
deterministically. (Q37)

**19. Why test against real PostgreSQL?** Constraints, locks, isolation and privileges are the
point; SQLite or mocks would not test them. (Q6)

**20. What would you change for production?** Real identity provider, deployment and CI, a
fault-injection campaign, observability, and scaling the worker. Chapter 18 lists the honest
weaknesses. (§18.4, §18.7)

**21. Config B has validation and RBAC. What does Config C add?** The policy engine, the approval
gate, idempotent replay and verification, and the model never choosing tools or amounts. A test
shows B processing a ₹14,160 refund with no approval. (Q69, §10.5)

**22. What does a LangGraph checkpoint contain, and why is it not the source of truth?** State
values, pending writes, next nodes and interrupts. It can be stale; every node re-reads the
database, and approvals are re-read from their table. (§9.8, §9.16)

**23. What did the benchmark show?** On 121 held-out scenarios, with the same 3B model for B and C:
C 87.6 %, A 76.9 %, B 23.4 %. B and C share the model and tools, so the 64-point gap is the control
layer. C failed safely (10 of its 15 failures asked instead of acting); B missed every approval
and executed seven unauthorized actions. This is a small synthetic set, not a real-world rate.
(§12.15, §12.16, Ch. 12 Q10)

**24. How did you keep the comparison honest?** Metrics were fixed in Phase 1 and the held-out set
was frozen by hash. Tuning used dev traces only, and each round was committed with its reports.
The statistical test was written down before B and C saw held-out. Only first held-out runs are
cited. A bug found during a held-out run was declared before it was fixed. (§12.13–12.16)

# What not to claim

- Do not present the benchmark numbers as real-world rates. They come from 121 synthetic
  scenarios written by the team that built the system, run on one 3B local model. Say "on our
  held-out set, C scored 87.6 %", not "FlowOps automates 88 % of operations".
- Do not quote A's later 100 % held-out run, or C's 100 % on dev. The citable numbers are the first
  held-out runs: C 87.6 %, A 76.9 %, B 23.4 %.
- Do not say C beats B "with any model". Two small models of one family were measured: the 3B,
  and a 7B in a later pre-registered check where the gap stayed 65 points (§12.17).
- Do not oversell the authentication: email + password (scrypt, lockout, revocation, rate limits)
  and two-step sign-in for admins and approvers, tested, but no single sign-on.
- Do not call the audit log tamper-proof. It is tamper-evident.
- Do not claim production operation or scaling experience: the production stack is verified in
  CI, not yet run with real traffic.

Chapter 20 §20.5 is the maintained version of this list.


# The must-know reading list (generated)

Every section marked ★ in the handbook, in order. Generated from `docs/handbook/priorities.txt` at build time, so it always matches the handbook. Reading these is roughly a third of the chapters.

| Section | Title |
|---|---|
| 1.1 | What FlowOps AI is |
| 1.2 | The business problem: departments that do not share state |
| 1.4 | Why AI, and why not *only* AI |
| 1.7 | Complete system capabilities and their status |
| 1.8 | One end-to-end example |
| 2.1 | The architecture in one picture |
| 2.2 | Architectural style: a modular monolith |
| 2.7 | LLM integration architecture (Implemented · Tested, Phase 4) |
| 2.8 | Orchestration architecture (Implemented · Tested, Phase 5) |
| 2.10 | Request lifecycle |
| 2.11 | The ToolExecutor: the single write path (Implemented · Tested, Phase 3) |
| 3.4 | One request, step by step: `GET /api/v1/me` |
| 3.9 | Database transactions in the backend |
| 3.12 | Authorization: role-based access control |
| 3.17 | Testing approach |
| 4.1 | PostgreSQL fundamentals this project relies on |
| 4.5 | Constraints: the invariants the database enforces |
| 4.7 | Transactions, isolation and locking in practice |
| 4.8 | Idempotency at three levels |
| 4.9 | Audit logging in the database |
| 5.1 | What an LLM is |
| 5.2 | Tokenization |
| 5.3 | Embeddings and vector representations |
| 5.4 | The Transformer architecture |
| 5.5 | Self-attention: Q, K, V and scaled dot-product attention |
| 5.11 | Inference: logits, softmax, temperature, top-k, top-p |
| 5.13 | Hallucinations: causes and defences |
| 5.14 | One FlowOps request, from text to validated JSON |
| 6.1 | The design rule: the model advises, code decides |
| 6.3 | Structured outputs: three levels that are easy to confuse |
| 6.4 | JSON Schema and validation: two schemas per call |
| 6.5 | Retries, repair and fallbacks: `call_structured()` |
| 6.6 | Function / tool calling |
| 7.1 | What RAG is and why it is needed |
| 7.6 | Semantic, lexical and hybrid search |
| 7.10 | Retrieval evaluation: measured |
| 8.5 | Measured: structured output on the local model |
| 8.9 | When LangChain is useful, and why FlowOps does not use it |
| 9.1 | What LangGraph is, and why FlowOps uses it |
| 9.2 | StateGraph and state |
| 9.4 | Nodes |
| 9.5 | Edges and conditional edges: one table |
| 9.7 | The FlowOps graph, executed step by step |
| 9.8 | Checkpointing and persistence |
| 9.9 | Interrupts and human-in-the-loop |
| 9.10 | Resume and recovery |
| 9.13 | Configs A, B and C compared |
| 10.1 | Chatbots, conventional automation and agents |
| 10.3 | The ReAct pattern |
| 10.5 | Tool selection and tool calling |
| 10.7 | Reflection and verification |
| 10.9 | Human approval and bounded autonomy |
| 10.11 | Why uncontrolled agent autonomy is dangerous |
| 10.12 | How FlowOps makes decisions and prevents unauthorised operations |
| 10.13 | The first live run: what a 3B model did with B and C |
| 10.14 | What B did on the benchmark: an agent without a control layer |
| 11.1 | The shape every workflow shares |
| 11.6 | Config A: the same workflows from text |
| 11.8 | Refunds in production: manual payouts (Phase 12) |
| 12.1 | Why LLM applications need evaluation |
| 12.3 | FlowOps-Bench: what it is and is not |
| 12.11 | Results |
| 12.13 | Tuning, overfitting and a consumed held-out set |
| 12.15 | The A/B/C comparison on held-out |
| 12.16 | What the comparison shows, and what it does not |
| 12.17 | The model-size experiment: 3B against 7B |
| 13.1 | The reliability model in one paragraph |
| 13.2 | Idempotency |
| 13.5 | Transaction boundaries and partial failure |
| 13.10 | What Phase 3 implemented: the ToolExecutor as the reliability core |
| 13.11 | What Phase 7 found and fixed |
| 13.12 | Overload: answer fast, never hang (Phase 11) |
| 13.13 | Knowing when something is wrong: heartbeats, checks, alerts (Phase 12) |
| 14.1 | The core idea: the LLM is on the untrusted side |
| 14.2 | Defence in depth, ranked |
| 14.4 | Approvals: payload-bound, single-use, four-eyes (ADR-0009) |
| 14.8 | Prompt-injection corpus against a compromised model (Phase 7) |
| 14.9 | Authentication, revocation and rate limiting (Implemented · Tested; 2026-11-22) |
| 14.10 | Password reset by email, and what an email may contain (Phase 12) |
| 14.11 | Two-step sign-in: TOTP, a secret that is never stored, two gates (Phase 13) |
| 14.12 | Personal data: retention and erasure without breaking the audit chain (Phase 13) |
| 15.1 | What the dashboard is for |
| 15.2 | Architecture and the design system |
| 15.3 | Types generated from the API |
| 15.4 | The API client and the error model |
| 15.5 | Guided forms first |
| 15.6 | The run timeline |
| 15.11 | How it was tested |
| 16.4 | Decisions that trade capability for simplicity |
| 17.6 | Containers and CI (Implemented; the Docker path is verified in CI only) |
| 17.7 | Production deployment (Implemented; verified in CI on every change) |
| 18.1 | The biggest limitation right now: measured on a small synthetic set with one small model |
| 18.4 | Architectural weaknesses (honest assessment) |
| 19.11 | Phases 6–10: evaluation results, hardening, the dashboard, deployment, the review |
| 20.1 | 30-second introduction |
| 20.2 | 2-minute explanation |
| 20.3 | 5-minute technical walkthrough (outline) |
| 20.4 | Most challenging engineering decisions |
| 20.5 | What not to claim |
| 20.6 | Difficult follow-ups to prepare |

100 sections are ★ must know, 137 ☆ good to know, 28 ▫ reference.

