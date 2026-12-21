# 20. Complete Project Explanation for Interviews

> **Chapter status.** Final (Phase 10, 2026-11-21), with the real benchmark numbers. Every
> explanation below is true of the repository at this edition; the numbers are pinned to the report
> files by `test_headline_numbers.py`.

## 20.1 30-second introduction

"FlowOps AI is a backend platform that automates Sales, Support and Finance requests for a
synthetic B2B company over one shared PostgreSQL database. The idea is that the LLM only
understands language and chooses between options the code has already made eligible. Money,
permissions, policy limits, approvals and idempotency are enforced by deterministic code and by
the database itself. I've built and tested the deterministic system (one guarded write path,
a policy engine, payload-bound approvals, a hash-chained audit log, a transactional outbox, and
rule-based workflows for all three departments), the LLM layer (validated structured calls with
fallbacks, four narrow agent tasks, hybrid retrieval with measured metrics), and two LLM
architectures on top: a LangGraph workflow that pauses durably for human approval, and a plain
tool-calling agent as the baseline. I also built a pre-registered benchmark of 180 scenarios with a
hash-frozen held-out split. On the held-out scenarios, with the same local 3B model for both LLM
configurations, the controlled workflow scored 87.6 %, the rule-based baseline 76.9 % and the plain
agent 23.4 %. The plain agent missed every approval and executed seven unauthorized actions; the
controlled workflow executed none. It has a React dashboard on a typed API, runs in Docker, and CI
runs everything, including the Docker stack end to end.""

## 20.2 2-minute explanation

Add to the 30-second version:

- **Problem:** departments working in separate tools produce duplicates, inconsistent state and
  unauthorized or untraceable actions. One shared, constraint-protected database removes the
  synchronization problem. Hand-offs are rows in a transactional outbox.
- **Design principle:** a bounded action space. Code computes eligible actions, and the LLM picks
  among them only where language matters. Every write goes through one guarded path: validate,
  authorize as the human, check policy, gate on a payload-bound four-eyes approval, deduplicate,
  commit with an audit row, then read back to verify.
- **Evidence:** 1,205 tests against real PostgreSQL, plus 17 dashboard tests, all in CI. Every constraint has a test asserting the
  exact constraint name. The app role provably cannot delete anything or edit audit rows.
  Concurrent refunds are raced with real threads. Each LLM task is tested for valid output,
  invalid output → repair → fallback, timeout → retry → fallback, and out-of-list choices.
  The LangGraph workflow is tested on every conditional edge, across a simulated process restart,
  against the failure matrix, and against 12 bypass attempts.
- **Measured LLM findings:** on the local 3B model, LangChain's default structured output failed
  12 of 12 (the provider rejected regex patterns in the schema, a bug FlowOps had already fixed by
  sending a reduced schema and validating the full one); FlowOps' `understand` passed 12 of 12.
  Hybrid retrieval had the best Recall@5 (0.900) but the worst paraphrase Recall@1, and I can
  explain why (§7.10).
- **Evaluation:** 180 scenarios, 121 held out and hash-frozen. Grading is outcome-based on the
  final database state, never an LLM judge. Wilson intervals and McNemar tests, because small
  differences are not meaningful at this size. Held-out results (first runs): C 87.6 %
  [83.8, 90.6], A 76.9 %, B 23.4 %. C beats A by 10.7 points (p = 0.007) and B by 64 points.
  The statistical analysis was written down before B and C saw the held-out set.

## 20.3 5-minute technical walkthrough (outline)

1. **Architecture** (1 min): modular monolith, why not microservices; module rules; Figure 2.1 vs
   what exists (Figure 2.2).
2. **Data model** (1.5 min): shared entities across departments; three invariants worth showing:
   `status_matches_amounts`, the partial unique index on open leads, the four-eyes CHECK; why the
   database enforces them even though services will too.
3. **Security** (1 min): two roles, the audit trigger, JWT checks, role from the database; the LLM
   is not a principal.
4. **The control layer** (1 min): executor stages (Figure 2.7) and the refund example from
   Chapter 1 §1.8, which Config A runs today; the LLM steps are Phase 5.
5. **The LLM layer** (1 min): "the model advises, code decides"; `call_structured()` (retry, one
   repair, typed failure); grounding checks; one measured finding (§8.5 or §7.10).
6. **Evaluation** (0.5 min): the ablation A/B/C and why it was pre-registered.

## 20.4 Most challenging engineering decisions

- **Making invariants database-enforced** rather than service-enforced, and accepting the
  denormalized `amount_paid` to make that possible.
- **Two database roles** after the first setup ran the app as superuser (ADR-0014). The lesson
  was that conventions like "we never delete invoices" should be privileges, not promises.
- **Not trusting autogenerated migrations**: the review caught a crash and three silently missing
  foreign keys.
- **Designing the benchmark before the system**, so the comparison cannot be tuned afterwards.
- **Replay before policy in the executor** (Phase 3): the design checked idempotent replay after
  the approval gate, which would block a retried, already-completed action on its own consumed
  approval. Found while writing the tests; the order was changed (Q41).
- **Two schemas per LLM call** (Phase 4): the local model's grammar engine rejected regex
  patterns, so the schema *sent* drops constraint keywords while validation keeps them all; for
  `disambiguate` the sent schema is an enum of the offered ids (§6.4).
- **Not adopting LangChain**, decided by measurement on the target model rather than by taste
  (§8.5, §8.9).
- **Fixing the comparison before the results** (Phase 6): the statistical test, the per-scenario
  outcome and the "list every scenario a baseline wins" rule were committed before B or C ran on
  held-out, so the analysis could not be chosen to flatter C (§12.15).
- **Keeping B a fair baseline** (Phase 6): B got four rounds of dev fixes (crashes, prompt,
  repeated-failure note, cut-off repair) but no policy check, approval or verification, so it
  stayed "C minus the control layer", not a strawman (§12.14).
- **Not fixing a held-out bug mid-run** (Phase 6): a credit-note crash seen during B's held-out
  run was declared and fixed only after its report and the comparison were done (§12.16, §10.14).

- **Asserting the database, not the status** (Phase 7): the failure tests count the rows of every
  business table and kill the process at named points. That is what found a refund paid out above
  the balance under the reduced executor (§13.11).
- **Business time versus security time** (Phase 8): freezing the clock for a demo broke sign-in,
  because token expiry is checked against real time; tokens now always use the real clock (§15.7).
- **Testing the README from a clean clone** (Phase 9): it found three hidden dependencies (§17.2).
- **Pinning the documentation to the data** (Phase 10): headline numbers are recomputed from the
  reports by a test, and every route's authorization is classified by a test.

## 20.5 What not to claim

- Do **not** present the benchmark numbers as real-world rates. They come from 121 synthetic
  scenarios written by the team that built the system, run on one local 3B model. Say "on our
  held-out set", always.
- Do **not** quote the 100 % numbers (A's held-out run after the declared fixes, C's tuned dev
  run). Quote the first held-out runs: C 87.6 % [83.8, 90.6], A 76.9 % [68.6, 83.5], B 23.4 %
  [19.4, 28.0] (Chapter 12 §12.11).
- Do **not** say the control layer beats a plain agent "with any model". Two small models of
  one family were measured (3B, then 7B in §12.17: the gap stayed 65 points). Say "with
  both models we tried".
- Do **not** oversell the auth. It is email + password with scrypt hashes, lockout, token
  revocation, rate limits and two-step sign-in (required for admins and approvers), tested; it has
  no single sign-on, and nobody outside the project has tested it.
- Do **not** say personal data never reaches the LLM provider. Emails, phone numbers and similar
  identifiers are masked; names and addresses are not (§14.7).
- Do **not** call the audit log tamper-proof. It is tamper-evident.
- Do **not** claim production operation or scaling experience from this project. It ships a
  production stack verified in CI (HTTPS, backups, restore drill), but it has not run real traffic.

## 20.6 Difficult follow-ups to prepare

- "Isn't the database doing too much? Business logic in CHECK constraints is hard to evolve." The
  constraints encode invariants, not workflows: arithmetic, status/amount consistency, uniqueness.
  These change rarely and must never be violated. Workflow logic stays in services and transition
  tables.
- "How do you know the LLM layer will help at all?" Measured: on held-out, C beat the rule-based
  A by 10.7 points (p = 0.007), mostly on phrasings A's rules did not know, and beat the plain
  agent B by 64 points on the same model. The honest follow-up: one 3B model, a synthetic set,
  and A's run is from an older commit.
- "What happens when the model is down?" Implemented and tested per task: transient errors are
  retried with jittered backoff, then the task falls back (rule parser, template, or a human) with
  a typed failure such as `llm_unavailable`. A run never continues on unvalidated output.
