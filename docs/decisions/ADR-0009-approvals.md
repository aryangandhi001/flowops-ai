# ADR-0009 — Payload-bound, single-use, four-eyes approvals

- **Status:** Accepted · **Date:** 2026-11-12

## Context
"Human in the loop" is only meaningful if the human's decision is necessary, cannot be
forged, applies to exactly what was reviewed, and cannot be reused.

## Decision
Approval requests freeze the canonical action payload and store its SHA-256; the executor
recomputes and compares at execution time. Approvers need the specific approve permission and
must not be the requester (service check + DB CHECK). Approvals expire, are consumed by a
conditional `UPDATE … WHERE status='approved'` inside the business transaction, and policy is
re-evaluated at execution time. The LLM has no approval tool and no principal. The LangGraph
interrupt is only a pause mechanism.

## Consequences
- ➕ Each bypass in `05-security-approvals.md §3.1` maps to a specific mechanism and test.
- ➖ Approver workload; each approval-gated action adds human latency (measured, reported).
- ➖ Single role per user and no delegation/escalation chains. Real organisations need both.

## Revisit when
Approval volume makes manual review a bottleneck (then: risk-based thresholds, batch approval
UI, delegation rules), never by letting the system approve itself.
