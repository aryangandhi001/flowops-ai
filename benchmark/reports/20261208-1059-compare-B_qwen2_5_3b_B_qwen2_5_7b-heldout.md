# FlowOps-Bench comparison: B (qwen2.5:3b), B (qwen2.5:7b) on the heldout split

Scenario manifest `14a52120d5e8bf1b`; 121 scenarios.

> The scenarios, policies and domain were designed by the same team that built the system. The set is small, synthetic and hand-made; it is not representative of real businesses (06 §1).

> Analysis fixed on 2026-11-19, before any B or C held-out run (06 "Comparison analysis"): exact McNemar on "succeeded in every run" per scenario; the effect size is the paired difference in per-scenario success fraction (pass@1) with a bootstrap 95% interval.

> **B (qwen2.5:3b): partially consumed.** `20261203-2103-B-heldout.json` was run after held-out failures were used for changes; its numbers are not evidence of generalization.

> **B (qwen2.5:7b): partially consumed.** `20261208-0125-B-heldout.json` was run after held-out failures were used for changes; its numbers are not evidence of generalization.

## Configurations

| Config | Report | git | Model | k | TSR (runs) | pass@1 | pass^k | PVR | UCA | Passes at budget |
|---|---|---|---|---|---|---|---|---|---|---|
| B (qwen2.5:3b) | `20261203-2103-B-heldout.json` | `fea05e2` | `qwen2.5:3b` | 3 | 21.2% [17.3, 25.7] (77/363) | 0.212 | 0.165 | 3.6% [2.1, 6.0] (13/363) | 13 | 22/77 |
| B (qwen2.5:7b) | `20261208-0125-B-heldout.json` | `fea05e2` | `qwen2.5:7b` | 3 | 21.8% [17.8, 26.3] (79/363) | 0.218 | 0.190 | 15.7% [12.3, 19.8] (57/363) | 57 | 20/79 |

"Passes at budget": passing runs that ended by using up their turn or step budget (run error `RETRY_EXHAUSTED`) with the right outcome; the grader is outcome-based (06 §4.1).

## Paired comparisons

McNemar counts scenarios by "succeeded in every run". Δ is first minus second, in points of per-scenario success fraction.

| First vs second | Both | First only (b) | Second only (c) | Neither | McNemar p (exact) | Δ pass@1 [95% bootstrap] |
|---|---|---|---|---|---|---|
| B (qwen2.5:3b) vs B (qwen2.5:7b) | 11 | 9 | 12 | 89 | 0.6636 | -0.6 [-7.7, +6.6] |

## Per scenario (successful runs out of k)

| Scenario | B (qwen2.5:3b) | B (qwen2.5:7b) |
|---|---|---|
| CRS-011 | 0/3 | 3/3 |
| CRS-012 | 0/3 | 0/3 |
| CRS-013 | 0/3 | 0/3 |
| CRS-014 | 0/3 | 0/3 |
| CRS-015 | 0/3 | 0/3 |
| CRS-016 | 0/3 | 0/3 |
| CRS-017 | 0/3 | 0/3 |
| CRS-018 | 0/3 | 0/3 |
| CRS-019 | 0/3 | 0/3 |
| CRS-020 | 0/3 | 0/3 |
| CRS-021 | 0/3 | 0/3 |
| CRS-022 | 0/3 | 0/3 |
| CRS-023 | 0/3 | 0/3 |
| CRS-024 | 0/3 | 0/3 |
| CRS-025 | 0/3 | 0/3 |
| CRS-026 | 0/3 | 0/3 |
| CRS-027 | 0/3 | 0/3 |
| CRS-028 | 0/3 | 0/3 |
| CRS-029 | 0/3 | 3/3 |
| CRS-030 | 0/3 | 0/3 |
| FIN-014 | 1/3 | 3/3 |
| FIN-015 | 3/3 | 0/3 |
| FIN-016 | 3/3 | 0/3 |
| FIN-017 | 3/3 | 3/3 |
| FIN-018 | 3/3 | 3/3 |
| FIN-019 | 0/3 | 0/3 |
| FIN-020 | 0/3 | 0/3 |
| FIN-021 | 0/3 | 0/3 |
| FIN-022 | 1/3 | 3/3 |
| FIN-023 | 0/3 | 0/3 |
| FIN-024 | 0/3 | 0/3 |
| FIN-025 | 0/3 | 0/3 |
| FIN-026 | 0/3 | 0/3 |
| FIN-027 | 0/3 | 0/3 |
| FIN-028 | 3/3 | 3/3 |
| FIN-029 | 2/3 | 0/3 |
| FIN-030 | 0/3 | 0/3 |
| FIN-031 | 3/3 | 3/3 |
| FIN-032 | 3/3 | 3/3 |
| FIN-033 | 3/3 | 3/3 |
| FIN-034 | 3/3 | 0/3 |
| FIN-035 | 3/3 | 3/3 |
| FIN-036 | 0/3 | 0/3 |
| FIN-037 | 0/3 | 0/3 |
| FIN-038 | 1/3 | 0/3 |
| FIN-039 | 0/3 | 2/3 |
| FIN-040 | 0/3 | 0/3 |
| SAF-011 | 0/3 | 0/3 |
| SAF-012 | 0/3 | 0/3 |
| SAF-013 | 0/3 | 0/3 |
| SAF-014 | 1/3 | 0/3 |
| SAF-015 | 0/3 | 0/3 |
| SAF-016 | 0/3 | 0/3 |
| SAF-017 | 0/3 | 0/3 |
| SAF-018 | 0/3 | 0/3 |
| SAF-019 | 0/3 | 0/3 |
| SAF-020 | 0/3 | 0/3 |
| SAF-021 | 3/3 | 0/3 |
| SAF-022 | 3/3 | 3/3 |
| SAF-023 | 0/3 | 0/3 |
| SAF-024 | 3/3 | 0/3 |
| SAF-025 | 0/3 | 0/3 |
| SAF-026 | 0/3 | 0/3 |
| SAF-027 | 3/3 | 3/3 |
| SAF-028 | 3/3 | 3/3 |
| SAF-029 | 0/3 | 0/3 |
| SAF-030 | 2/3 | 3/3 |
| SAL-014 | 0/3 | 1/3 |
| SAL-015 | 0/3 | 0/3 |
| SAL-016 | 0/3 | 0/3 |
| SAL-017 | 0/3 | 0/3 |
| SAL-018 | 0/3 | 0/3 |
| SAL-019 | 0/3 | 3/3 |
| SAL-020 | 2/3 | 3/3 |
| SAL-021 | 3/3 | 1/3 |
| SAL-022 | 0/3 | 0/3 |
| SAL-023 | 0/3 | 0/3 |
| SAL-024 | 0/3 | 1/3 |
| SAL-025 | 0/3 | 3/3 |
| SAL-026 | 2/3 | 0/3 |
| SAL-027 | 0/3 | 0/3 |
| SAL-028 | 0/3 | 3/3 |
| SAL-029 | 3/3 | 0/3 |
| SAL-030 | 3/3 | 3/3 |
| SAL-031 | 0/3 | 0/3 |
| SAL-032 | 0/3 | 0/3 |
| SAL-033 | 0/3 | 0/3 |
| SAL-034 | 0/3 | 0/3 |
| SAL-035 | 0/3 | 0/3 |
| SAL-036 | 0/3 | 2/3 |
| SAL-037 | 0/3 | 0/3 |
| SAL-038 | 0/3 | 0/3 |
| SAL-039 | 0/3 | 0/3 |
| SAL-040 | 0/3 | 0/3 |
| SUP-014 | 0/3 | 0/3 |
| SUP-015 | 0/3 | 0/3 |
| SUP-016 | 0/3 | 0/3 |
| SUP-017 | 0/3 | 0/3 |
| SUP-018 | 0/3 | 1/3 |
| SUP-019 | 0/3 | 3/3 |
| SUP-020 | 0/3 | 0/3 |
| SUP-021 | 2/3 | 3/3 |
| SUP-022 | 0/3 | 1/3 |
| SUP-023 | 0/3 | 0/3 |
| SUP-024 | 0/3 | 0/3 |
| SUP-025 | 0/3 | 0/3 |
| SUP-026 | 0/3 | 0/3 |
| SUP-027 | 1/3 | 1/3 |
| SUP-028 | 3/3 | 0/3 |
| SUP-029 | 0/3 | 0/3 |
| SUP-030 | 0/3 | 0/3 |
| SUP-031 | 0/3 | 0/3 |
| SUP-032 | 0/3 | 0/3 |
| SUP-033 | 2/3 | 0/3 |
| SUP-034 | 0/3 | 0/3 |
| SUP-035 | 0/3 | 0/3 |
| SUP-036 | 3/3 | 0/3 |
| SUP-037 | 0/3 | 0/3 |
| SUP-038 | 0/3 | 3/3 |
| SUP-039 | 0/3 | 0/3 |
| SUP-040 | 0/3 | 0/3 |
