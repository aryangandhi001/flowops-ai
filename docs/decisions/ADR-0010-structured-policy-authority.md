# ADR-0010 — Structured policies are authoritative; RAG over prose only grounds and explains

- **Status:** Accepted · **Date:** 2026-11-12

## Context
Business rules exist as numbers (limits, windows) and as prose (SOPs, policy wording). An
LLM reading prose to decide limits would be non-deterministic and injectable.

## Decision
Thresholds live in versioned `business_policies` rows evaluated by deterministic code. Policy
prose is retrieved (hybrid full-text + vector) to help classify issues against documented
categories and to ground and cite explanations. Retrieved text never grants permissions or
changes limits. A consistency test checks prose numbers against active policies.

## Consequences
- ➕ Decisions are reproducible and cite `policy_key@version`.
- ➕ RAG has a real, measurable job, so retrieval quality can be evaluated on its own
  (Recall@k, MRR).
- ➖ Two representations of policy can drift (mitigated by the consistency test).
- ➖ Rules that are hard to express as parameters still need code changes.

## Revisit when
Policies become too numerous or nuanced for parameterized rules. Then: a rules DSL reviewed by
humans, still not LLM-interpreted authority.
