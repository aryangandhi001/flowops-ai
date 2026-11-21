# 22. Glossary and References

> **Chapter status.** Final (Phase 10): terms from all chapters, including Phases 6–10. The external reference list is kept in
> `docs/handbook/references.md`; links are checked before each release build.

## 22.1 Glossary

| Term | Meaning (as used in FlowOps) |
|---|---|
| `llm_calls` | One row per model attempt: purpose, prompt version, attempt, status, tokens, latency, cost, request hash, redacted validated output |
| `use_alter` | SQLAlchemy flag: create this foreign key with `ALTER TABLE` after the tables, to break reference cycles |
| ACID | Atomicity, consistency, isolation, durability: the guarantees of a database transaction |
| Alembic | Schema-migration tool for SQLAlchemy; each revision has `upgrade()` and `downgrade()` |
| Approval request | A row that freezes one exact action payload (and its SHA-256) for a human decision; single-use, four-eyes, expiring |
| ASGI | Python's asynchronous server/application interface; uvicorn is the server, FastAPI the app |
| Audit log | Append-only, hash-chained record of every business write and blocked attempt |
| Bounded action space | Code computes the eligible actions; the LLM may only choose among them (ADR-0005) |
| BPE (byte-pair encoding) | Subword tokenization that repeatedly merges the most frequent adjacent pair; byte-level BPE starts from the 256 byte values, so nothing is ever unknown (§5.2) |
| Business number | Human-readable identifier such as `INV-1001`, assigned by a database sequence |
| Causal mask | −∞ added to attention scores for later positions so a token cannot attend to the future (§5.5) |
| CHECK constraint | A boolean rule on a row's columns that the database enforces on every write |
| Chunk | The unit of policy prose that is indexed, retrieved and cited; in FlowOps one section with its heading path (§7.3) |
| Compensation | A new, audited action that semantically undoes an earlier one (e.g. cancelling an order); never a deletion |
| Config A / B / C | Deterministic automation / basic LLM tool calling / the FlowOps architecture: the three benchmark configurations |
| Confused deputy | A privileged component tricked into acting for someone without that privilege |
| Constrained decoding | The server masks tokens that would violate a grammar compiled from a JSON Schema; guarantees shape, not meaning (§6.3) |
| Consumed held-out set | A held-out split whose failures were used to change the system; later reports on it carry a "partially consumed" banner and are not cited (Ch. 12 §12.13) |
| Context window | Maximum prompt + output tokens a model attends over (32,768 for Qwen2.5-3B) (§5.12) |
| Dependency injection | Passing collaborators (session, clock, user) into code instead of creating them inside it |
| Embedding | A learned vector for a token, or (sentence embedding) for a whole text; similar meaning → nearby vectors (§5.3) |
| Escalation | A recorded hand-off of a decision the system declined to make, with a reason code |
| Fallback (LLM) | The deterministic answer a task returns when the model is disabled, unavailable or invalid: rule parser, standard rule or template (§6.1) |
| Fault injection | Deliberately making a dependency fail (timeout, lost connection, process death) at a named point to test recovery (Ch. 13 §13.9) |
| Four-eyes rule | The approver must be a different person from the requester |
| Generated API types | TypeScript types produced from the API's OpenAPI document (`openapi-typescript`), so the frontend cannot drift from the backend (Ch. 15 §15.3) |
| GQA (grouped-query attention) | Several query heads share one key/value head; shrinks the KV cache (Qwen2.5-3B: 16 query, 2 KV heads) (§5.6) |
| Grounding check | Code that verifies every id, reference or amount in model output occurs in the source facts (`agents/factcheck.py`) |
| Hallucination | Fluent output not supported by the input or by fact (§5.13) |
| Held-out set | Scenarios never used during development; hash-frozen before the first run |
| Hybrid search | Full-text and vector search fused into one ranking; FlowOps uses RRF (§7.6) |
| Idempotency | Repeating an operation has the same effect as doing it once |
| Import contract | A rule checked by import-linter, e.g. "the model layer never imports anything that writes" (Ch. 13 §13.11) |
| Isolation level | How much concurrent transactions can see of each other (read committed, repeatable read, serializable) |
| JWT | JSON Web Token: signed claims (`sub`, `exp`, …) in `header.payload.signature` form |
| Keyset pagination | Paging by the last key seen (`cursor`) instead of an offset, so new rows never cause skips or repeats (Ch. 15 §15.4) |
| KV cache | Stored keys and values of earlier tokens so each generated token needs one new row of work (§5.12) |
| McNemar test | Exact paired test on per-scenario outcomes; only the discordant scenarios (one config passes, the other fails) carry information (Ch. 12 §12.15) |
| MRR | Mean reciprocal rank of the first relevant result (§7.10) |
| MVCC | Multi-version concurrency control: PostgreSQL keeps row versions so readers and writers do not block |
| Negative control | A run with the protection removed, to prove a test can fail (e.g. the payment race without the row lock) (Ch. 13 §13.11) |
| Optimistic locking | A `version` column checked in each UPDATE; a concurrent change makes the update match zero rows |
| Outbox (transactional) | Event rows written in the same transaction as the business change, processed later by a worker |
| Partial unique index | Uniqueness enforced only among rows matching a WHERE condition |
| pass@1, pass^k | Expected single-run success; fraction of scenarios where all k runs succeed |
| Pre-registration | Fixing metrics, splits and the analysis before seeing results, so they cannot be chosen to flatter the system (Ch. 12) |
| Problem+json | RFC 9457 error format: `type`, `title`, `status`, `detail` (+ FlowOps `code`) |
| Prompt injection | Instructions hidden in untrusted text (a request, a document) aimed at the model; direct or indirect |
| Quantization | Storing weights in fewer bits (Q4_K_M ≈ 4.5 bits) to fit memory, at a small quality cost |
| RBAC | Role-based access control: permissions attached to roles, roles to users |
| Readiness / liveness | "Can it serve now?" vs "is the process alive?" probes |
| Recall@k | Share of the relevant items found in the top k results (§7.10) |
| Reduced executor | Config B's executor: validation, RBAC, domain checks, constraints and audit, but no policy engine, approvals, replay or verification (Ch. 10) |
| Repair (LLM) | One extra call that sends the invalid reply and the validator's errors back to the model (§6.5) |
| RoPE | Rotary position embedding: rotates q and k by position so attention depends on relative position (§5.7) |
| RRF | Reciprocal rank fusion, Σ 1/(k + rank), k = 60: combines rankings without comparing scores (§7.6) |
| Savepoint | A nested point inside a transaction that can be rolled back on its own |
| SecretStr | Pydantic type that hides its value in reprs and logs |
| Server state / UI state | Data owned by the database and cached by TanStack Query, versus values that exist only on screen (Ch. 15 §15.2) |
| Smoke test (end-to-end) | A short script that drives the real stack through its main paths (`scripts/ui_smoke.py`, 29 checks) (Ch. 15, 17) |
| Temperature, top-k, top-p | Sampling controls: reshape the distribution; keep the k most likely tokens; keep the smallest set reaching mass p (§5.11) |
| Token | The unit a model reads and writes; an id in a fixed vocabulary (§5.2) |
| TSR | Task success rate: the share of scenario-runs whose final database state is fully correct |
| Wilson interval | A confidence interval for a proportion that stays within [0, 1] and behaves well near 0 and 1 |

## 22.2 Key equations

- Invoice outstanding: $\text{outstanding} = \text{total} - \text{credited} - (\text{paid} - \text{refunded})$
- Task success rate: $\text{TSR} = \frac{1}{N}\sum_i s_i$
- Cost per successful task: $\text{CPST} = \sum_i \text{cost}_i / \sum_i s_i$
- Exponential backoff: $d_n = d_0 \cdot 2^n$ (plus jitter; FlowOps sleeps $\mathcal{U}(0, 0.5 \cdot 2^n)$ s)
- Scaled dot-product attention: $\text{softmax}(QK^\top/\sqrt{d_k} + M)\,V$
- Softmax with temperature: $p_i = e^{z_i/\tau} / \sum_j e^{z_j/\tau}$
- Cross-entropy (next-token) loss: $\mathcal{L} = -\frac{1}{T}\sum_t \log P(x_t \mid x_{<t})$
- Cosine similarity: $\cos(a,b) = a\cdot b / (\lVert a\rVert \lVert b\rVert)$
- Reciprocal rank fusion: $\text{RRF}(d) = \sum_i 1/(60 + \text{rank}_i(d))$
- Recall@k $= |R \cap \text{top}_k| / |R|$; MRR $= \frac{1}{|Q|}\sum_q 1/\text{rank}_q$

## 22.3 References

The full list, separated into official documentation, standards and papers, is in
`docs/handbook/references.md`.
