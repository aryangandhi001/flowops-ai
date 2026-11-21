# 21. Learning Roadmap

> **Chapter status.** Final (Phase 10). The roadmap separates what to understand in theory, what
> to understand at implementation level, what to be able to debug and modify, what to explore with
> experiments, and what is optional. Everything it points at exists in the repository.

## 21.1 Learning order and prerequisites

```mermaid
flowchart LR
  P1["HTTP, REST, JSON"] --> P2["FastAPI + Pydantic (Ch. 3)"]
  D1["Relational modelling, keys, constraints"] --> D2["Transactions, isolation, MVCC (Ch. 4)"]
  D2 --> D3["SQLAlchemy sessions, Alembic (Ch. 3)"]
  P2 --> S1["AuthN, AuthZ, RBAC (Ch. 3, 14)"]
  D3 --> R1["Idempotency, outbox, retries (Ch. 13)"]
  S1 --> R1
  R1 --> W1["Workflow state machines (Ch. 11, Phase 3)"]
  L1["Tokens, embeddings (Ch. 5)"] --> L2["Transformer and attention (Ch. 5)"]
  L2 --> L3["Inference and sampling (Ch. 5)"]
  L3 --> L4["Structured output, tool calling (Ch. 6)"]
  L1 --> L5["RAG (Ch. 7)"]
  L4 --> L6["LangChain (Ch. 8)"]
  L6 --> L7["LangGraph (Ch. 9)"]
  W1 --> L7
  L7 --> A1["Agents and bounded autonomy (Ch. 10)"]
  L5 --> A1
  A1 --> E1["Evaluation (Ch. 12)"]
  A1 --> X1["LLM security (Ch. 14)"]
```

*Figure 21.1 — Prerequisite map. Left half (backend and data) is available now; right half (LLM
and agents) fills in Phases 4–5.*

## 21.2 Topics by depth

| Topic | Depth needed | Where in FlowOps | Status | Self-check |
|---|---|---|---|---|
| REST, HTTP status codes, problem+json | Implementation | `api/errors.py`, `04` | Available now | Why 401 vs 403 vs 404 for the dev-token endpoint in prod? |
| FastAPI dependency injection | Debug and modify | `api/deps.py` | Available now | Add a route guarded by a new permission and test it |
| Pydantic validation, settings | Debug and modify | `schemas/`, `core/config.py`, `policies/catalog.py` | Available now | Add a policy key with bounds; watch the validation tests |
| SQL constraints, partial unique indexes | Debug and modify | `models/`, migration | Available now | Write a violation test for a new CHECK using `violates()` |
| Transactions, isolation, MVCC, locking | Theory + implementation | Ch. 4 | Available now (locks: Phase 3) | Explain why check-then-insert races at READ COMMITTED |
| SQLAlchemy session semantics | Debug and modify | `database/` | Available now | Predict when SQL is emitted with `autoflush=False` |
| Alembic | Debug and modify | `migrations/` | Available now | Write a migration adding a column; pass the drift test |
| JWT, RBAC | Implementation | `core/security.py` | Available now | Explain the `alg: none` attack and the defence |
| Money with Decimal | Implementation | `core/money.py` | Available now | Show a float rounding error and its Decimal fix |
| Testing with real databases | Debug and modify | `tests/conftest.py` | Available now | Explain savepoint isolation and why no cleanup is needed |
| State machines and transition tables | Debug and modify | `services/*/states.py` | Phase 3 | Walk every refund transition |
| Idempotency and the outbox | Debug and modify | `tools/`, worker | Phase 3 | Crash between gateway call and commit: what happens? |
| Tokenization and embeddings | Theory + experiment | `experiments/tokenization/` (`make exp-tokens`) | Available now | Count tokens of an Indian-English request with ₹ amounts |
| Transformer and attention | Theory (with maths) + experiment | Ch. 5, `experiments/transformer/` | Available now | Derive the shapes of Q, K, V and the attention matrix |
| Structured output and validation | Implementation | `llm/`, `agents/`; `make exp-trace` | Available now | Explain JSON mode vs schema-constrained vs validated output |
| RAG, hybrid retrieval | Implementation + experiment | `retrieval/`; `make eval-retrieval` | Available now | Compute Recall@k and MRR by hand on three queries |
| LangChain | Experiment only | `experiments/langchain/` (`make exp-langchain`) | Available now | When is a direct SDK call simpler? |
| LangGraph | Debug and modify | `workflows/` | Phase 5 | Draw the graph and the condition on every edge |
| Agent architectures, ReAct | Theory | Ch. 10 | Phase 5 | Why is Config C not a ReAct loop? |
| Evaluation statistics (Wilson, McNemar) | Implementation | `evaluation/` | Phase 6 | Compute a Wilson interval for 97/121 |
| Fine-tuning, LoRA/QLoRA, serving | Optional | `STRETCH` | — | — |

## 21.3 Experiments to run on what exists today

1. Start the API (`make run-api`), get a token for `support.agent1@flowops.local`, call `/api/v1/me`,
   then deactivate the user in psql and call it again (expect 401).
2. In psql as the app role, try `DELETE FROM invoices WHERE id = 1` (expect permission denied), and
   as the owner try `UPDATE audit_logs SET action = 'x'` (expect the trigger's exception).
3. Insert a partial payment into a scratch transaction: update `amount_paid` on `INV-1002` without
   changing `status`, and read the constraint error.
4. Open two psql sessions and insert the same open lead (company + product) in both inside open
   transactions. Watch the second block, then fail when the first commits.
5. Run `pytest -k violates -q` and read `backend/tests/test_constraints.py` to see how each case is
   built.
6. `make exp-tokens`: count the tokens of your own Hinglish or Hindi request with four tokenizers;
   then change `₹` to `Rs.` and see which costs more.
7. In `experiments/transformer/attention_toy.py`, remove the causal mask and watch the assertion
   fail; change `D_K` and see the score scale change.
8. `make exp-trace`, then script the same garbage reply in a test with `ScriptedClient` and assert
   the repair, exactly as `test_llm.py::test_invalid_output_gets_one_repair_with_the_errors` does.
9. Add a paraphrase query to `benchmark/datasets/retrieval_queries.yaml`, label it *before*
   searching, run `make eval-retrieval`, and see which method finds it.
10. Set `rrf_k` to 10 in `search.py::rrf`, re-run the evaluation and compare paraphrase Recall@1
    with the committed report (then revert).
11. `cd backend && python -m app.evaluation.cli run --config A --split dev -k 1`, then open the
    Markdown report and find the per-scenario table and the error taxonomy (Ch. 12).
12. Run `flowops-bench compare` on the three committed held-out reports and recompute the A vs C
    McNemar p by hand from the discordant counts (17 and 4) (Ch. 12 §12.15).
13. In `test_failure_matrix.py`, break the payout error code (`PAYOUT_FAILED`) in `playbooks.py`
    and watch which assertion catches it; then revert (Ch. 13 §13.9).
14. Add a new attack to `tests/data/injection_corpus.yaml` (your own phrasing) and run
    `test_injection_corpus.py`: which control stops it? (Ch. 14 §14.8)
15. Add a route to any router without classifying it in `test_route_security.py` and watch
    `test_every_route_is_classified` fail (Phase 10).
16. With `FLOWOPS_FROZEN_NOW=2026-10-20T10:00:00+00:00 make run-api` and `make frontend-dev`,
    submit a refund in the dashboard, approve it as `finance.manager1`, and read its run timeline
    (Ch. 15).

