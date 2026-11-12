# ADR-0005 — Bounded action space: the LLM chooses among deterministic options

- **Status:** Accepted · **Date:** 2026-11-12

## Context
The most damaging LLM failures in business automation are acting outside the workflow
(wrong tool, wrong customer), inventing values (amounts, ids) and following injected
instructions.

## Options
1. Free tool use: the model sees all tools and generates all arguments (this is Config B).
2. **Bounded:** deterministic code computes eligible actions and builds their arguments from
   resolved records. The model picks one option id, and supplies only bounded fields
   (category, reason text).
3. No LLM decisions at all (this is Config A).

## Decision
Option 2 for Config C. Options 1 and 3 are kept as benchmark baselines.

## Consequences
- ➕ Invented ids and amounts are impossible by construction: a choice outside the list fails
  validation.
- ➕ Removes most of the damage an injection can do. What remains is choosing the worse of two
  *eligible* options, which the benchmark measures.
- ➖ Less flexible: requests outside the playbooks are escalated rather than improvised. This is
  the intended trade-off, and it is measured as over-escalation.
- ➖ Playbooks are hand-maintained domain knowledge.

## Revisit when
Benchmark data shows many correct-but-unplaybooked requests being escalated. Then the fix is
to extend playbooks or add a read-only exploration step, not to remove the bounds.
