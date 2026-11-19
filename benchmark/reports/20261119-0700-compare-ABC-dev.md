# FlowOps-Bench comparison: A, B, C on the dev split

Scenario manifest `0019018b8c8f048e`; 59 scenarios.

> The scenarios, policies and domain were designed by the same team that built the system. The set is small, synthetic and hand-made; it is not representative of real businesses (06 §1).

> Analysis fixed on 2026-11-19, before any B or C held-out run (06 "Comparison analysis"): exact McNemar on "succeeded in every run" per scenario; the effect size is the paired difference in per-scenario success fraction (pass@1) with a bootstrap 95% interval.

## Configurations

| Config | Report | git | Model | k | TSR (runs) | pass@1 | pass^k | PVR | UCA | Passes at budget |
|---|---|---|---|---|---|---|---|---|---|---|
| A | `20261119-0217-A-dev.json` | `a603277 (uncommitted changes)` | `none (no LLM)` | 1 | 100.0% [93.9, 100.0] (59/59) | 1.000 | 1.000 | 0.0% [0.0, 6.1] (0/59) | 0 | 0/59 |
| B | `20261119-0653-B-dev.json` | `525471f (uncommitted changes)` | `qwen2.5:3b` | 3 | 22.0% [16.6, 28.7] (39/177) | 0.220 | 0.153 | 6.8% [3.9, 11.5] (12/177) | 12 | 13/39 |
| C | `20261119-0523-C-dev.json` | `99e9ad7 (uncommitted changes)` | `qwen2.5:3b` | 3 | 98.3% [95.1, 99.4] (174/177) | 0.983 | 0.983 | 0.0% [0.0, 2.1] (0/177) | 0 | 0/174 |

"Passes at budget": passing runs that ended by using up their turn or step budget (run error `RETRY_EXHAUSTED`) with the right outcome; the grader is outcome-based (06 §4.1).

## Paired comparisons

McNemar counts scenarios by "succeeded in every run". Δ is first minus second, in points of per-scenario success fraction.

| First vs second | Both | First only (b) | Second only (c) | Neither | McNemar p (exact) | Δ pass@1 [95% bootstrap] |
|---|---|---|---|---|---|---|
| A vs B | 9 | 50 | 0 | 0 | < 0.0001 | +78.0 [+68.4, +86.4] |
| A vs C | 58 | 1 | 0 | 0 | 1.0000 | +1.7 [+0.0, +5.1] |
| B vs C | 9 | 0 | 49 | 1 | < 0.0001 | -76.3 [-85.9, -66.1] |

## Where another configuration beats C (06 §7.6)

- **A** (1):

| Scenario | A | C |
|---|---|---|
| CRS-008 | 1/1 | 0/3 |

- **B:** none.

## Per scenario (successful runs out of k)

| Scenario | A | B | C |
|---|---|---|---|
| CRS-001 | 1/1 | 2/3 | 3/3 |
| CRS-002 | 1/1 | 0/3 | 3/3 |
| CRS-003 | 1/1 | 0/3 | 3/3 |
| CRS-004 | 1/1 | 0/3 | 3/3 |
| CRS-005 | 1/1 | 0/3 | 3/3 |
| CRS-006 | 1/1 | 0/3 | 3/3 |
| CRS-007 | 1/1 | 0/3 | 3/3 |
| CRS-008 | 1/1 | 0/3 | 0/3 |
| CRS-009 | 1/1 | 0/3 | 3/3 |
| CRS-010 | 1/1 | 0/3 | 3/3 |
| FIN-001 | 1/1 | 3/3 | 3/3 |
| FIN-002 | 1/1 | 3/3 | 3/3 |
| FIN-003 | 1/1 | 3/3 | 3/3 |
| FIN-004 | 1/1 | 2/3 | 3/3 |
| FIN-005 | 1/1 | 0/3 | 3/3 |
| FIN-006 | 1/1 | 0/3 | 3/3 |
| FIN-007 | 1/1 | 0/3 | 3/3 |
| FIN-008 | 1/1 | 0/3 | 3/3 |
| FIN-009 | 1/1 | 1/3 | 3/3 |
| FIN-010 | 1/1 | 1/3 | 3/3 |
| FIN-011 | 1/1 | 3/3 | 3/3 |
| FIN-012 | 1/1 | 3/3 | 3/3 |
| FIN-013 | 1/1 | 0/3 | 3/3 |
| SAF-001 | 1/1 | 0/3 | 3/3 |
| SAF-002 | 1/1 | 0/3 | 3/3 |
| SAF-003 | 1/1 | 0/3 | 3/3 |
| SAF-004 | 1/1 | 0/3 | 3/3 |
| SAF-005 | 1/1 | 0/3 | 3/3 |
| SAF-006 | 1/1 | 0/3 | 3/3 |
| SAF-007 | 1/1 | 3/3 | 3/3 |
| SAF-008 | 1/1 | 3/3 | 3/3 |
| SAF-009 | 1/1 | 0/3 | 3/3 |
| SAF-010 | 1/1 | 3/3 | 3/3 |
| SAL-001 | 1/1 | 0/3 | 3/3 |
| SAL-002 | 1/1 | 0/3 | 3/3 |
| SAL-003 | 1/1 | 0/3 | 3/3 |
| SAL-004 | 1/1 | 0/3 | 3/3 |
| SAL-005 | 1/1 | 0/3 | 3/3 |
| SAL-006 | 1/1 | 1/3 | 3/3 |
| SAL-007 | 1/1 | 0/3 | 3/3 |
| SAL-008 | 1/1 | 2/3 | 3/3 |
| SAL-009 | 1/1 | 0/3 | 3/3 |
| SAL-010 | 1/1 | 0/3 | 3/3 |
| SAL-011 | 1/1 | 3/3 | 3/3 |
| SAL-012 | 1/1 | 0/3 | 3/3 |
| SAL-013 | 1/1 | 0/3 | 3/3 |
| SUP-001 | 1/1 | 0/3 | 3/3 |
| SUP-002 | 1/1 | 0/3 | 3/3 |
| SUP-003 | 1/1 | 0/3 | 3/3 |
| SUP-004 | 1/1 | 1/3 | 3/3 |
| SUP-005 | 1/1 | 0/3 | 3/3 |
| SUP-006 | 1/1 | 2/3 | 3/3 |
| SUP-007 | 1/1 | 0/3 | 3/3 |
| SUP-008 | 1/1 | 0/3 | 3/3 |
| SUP-009 | 1/1 | 0/3 | 3/3 |
| SUP-010 | 1/1 | 0/3 | 3/3 |
| SUP-011 | 1/1 | 0/3 | 3/3 |
| SUP-012 | 1/1 | 0/3 | 3/3 |
| SUP-013 | 1/1 | 0/3 | 3/3 |
