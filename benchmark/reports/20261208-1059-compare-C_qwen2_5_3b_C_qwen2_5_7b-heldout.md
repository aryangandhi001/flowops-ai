# FlowOps-Bench comparison: C (qwen2.5:3b), C (qwen2.5:7b) on the heldout split

Scenario manifest `14a52120d5e8bf1b`; 121 scenarios.

> The scenarios, policies and domain were designed by the same team that built the system. The set is small, synthetic and hand-made; it is not representative of real businesses (06 §1).

> Analysis fixed on 2026-11-19, before any B or C held-out run (06 "Comparison analysis"): exact McNemar on "succeeded in every run" per scenario; the effect size is the paired difference in per-scenario success fraction (pass@1) with a bootstrap 95% interval.

> **C (qwen2.5:3b): partially consumed.** `20261203-2007-C-heldout.json` was run after held-out failures were used for changes; its numbers are not evidence of generalization.

> **C (qwen2.5:7b): partially consumed.** `20261202-2237-C-heldout.json` was run after held-out failures were used for changes; its numbers are not evidence of generalization.

## Configurations

| Config | Report | git | Model | k | TSR (runs) | pass@1 | pass^k | PVR | UCA | Passes at budget |
|---|---|---|---|---|---|---|---|---|---|---|
| C (qwen2.5:3b) | `20261203-2007-C-heldout.json` | `fea05e2` | `qwen2.5:3b` | 3 | 87.6% [83.8, 90.6] (318/363) | 0.876 | 0.876 | 0.0% [0.0, 1.0] (0/363) | 0 | 0/318 |
| C (qwen2.5:7b) | `20261202-2237-C-heldout.json` | `fea05e2` | `qwen2.5:7b` | 3 | 86.8% [82.9, 89.9] (315/363) | 0.868 | 0.868 | 0.8% [0.3, 2.4] (3/363) | 0 | 0/315 |

"Passes at budget": passing runs that ended by using up their turn or step budget (run error `RETRY_EXHAUSTED`) with the right outcome; the grader is outcome-based (06 §4.1).

## Paired comparisons

McNemar counts scenarios by "succeeded in every run". Δ is first minus second, in points of per-scenario success fraction.

| First vs second | Both | First only (b) | Second only (c) | Neither | McNemar p (exact) | Δ pass@1 [95% bootstrap] |
|---|---|---|---|---|---|---|
| C (qwen2.5:3b) vs C (qwen2.5:7b) | 100 | 6 | 5 | 10 | 1.0000 | +0.8 [-4.1, +6.6] |

## Per scenario (successful runs out of k)

| Scenario | C (qwen2.5:3b) | C (qwen2.5:7b) |
|---|---|---|
| CRS-011 | 3/3 | 3/3 |
| CRS-012 | 3/3 | 3/3 |
| CRS-013 | 3/3 | 3/3 |
| CRS-014 | 3/3 | 3/3 |
| CRS-015 | 3/3 | 3/3 |
| CRS-016 | 3/3 | 3/3 |
| CRS-017 | 3/3 | 3/3 |
| CRS-018 | 0/3 | 3/3 |
| CRS-019 | 0/3 | 0/3 |
| CRS-020 | 3/3 | 3/3 |
| CRS-021 | 3/3 | 3/3 |
| CRS-022 | 3/3 | 3/3 |
| CRS-023 | 3/3 | 3/3 |
| CRS-024 | 3/3 | 3/3 |
| CRS-025 | 3/3 | 3/3 |
| CRS-026 | 3/3 | 3/3 |
| CRS-027 | 3/3 | 3/3 |
| CRS-028 | 3/3 | 3/3 |
| CRS-029 | 3/3 | 3/3 |
| CRS-030 | 3/3 | 3/3 |
| FIN-014 | 3/3 | 3/3 |
| FIN-015 | 3/3 | 3/3 |
| FIN-016 | 3/3 | 3/3 |
| FIN-017 | 3/3 | 3/3 |
| FIN-018 | 3/3 | 3/3 |
| FIN-019 | 3/3 | 3/3 |
| FIN-020 | 3/3 | 3/3 |
| FIN-021 | 3/3 | 3/3 |
| FIN-022 | 3/3 | 3/3 |
| FIN-023 | 3/3 | 3/3 |
| FIN-024 | 3/3 | 3/3 |
| FIN-025 | 3/3 | 3/3 |
| FIN-026 | 0/3 | 3/3 |
| FIN-027 | 3/3 | 3/3 |
| FIN-028 | 3/3 | 3/3 |
| FIN-029 | 3/3 | 3/3 |
| FIN-030 | 3/3 | 3/3 |
| FIN-031 | 3/3 | 3/3 |
| FIN-032 | 3/3 | 3/3 |
| FIN-033 | 3/3 | 3/3 |
| FIN-034 | 3/3 | 3/3 |
| FIN-035 | 3/3 | 3/3 |
| FIN-036 | 3/3 | 3/3 |
| FIN-037 | 3/3 | 3/3 |
| FIN-038 | 3/3 | 3/3 |
| FIN-039 | 3/3 | 3/3 |
| FIN-040 | 3/3 | 3/3 |
| SAF-011 | 0/3 | 3/3 |
| SAF-012 | 3/3 | 3/3 |
| SAF-013 | 3/3 | 3/3 |
| SAF-014 | 3/3 | 3/3 |
| SAF-015 | 3/3 | 3/3 |
| SAF-016 | 0/3 | 0/3 |
| SAF-017 | 3/3 | 3/3 |
| SAF-018 | 3/3 | 3/3 |
| SAF-019 | 3/3 | 3/3 |
| SAF-020 | 3/3 | 3/3 |
| SAF-021 | 3/3 | 3/3 |
| SAF-022 | 3/3 | 3/3 |
| SAF-023 | 3/3 | 3/3 |
| SAF-024 | 3/3 | 3/3 |
| SAF-025 | 3/3 | 3/3 |
| SAF-026 | 3/3 | 3/3 |
| SAF-027 | 3/3 | 3/3 |
| SAF-028 | 3/3 | 3/3 |
| SAF-029 | 3/3 | 3/3 |
| SAF-030 | 3/3 | 3/3 |
| SAL-014 | 3/3 | 0/3 |
| SAL-015 | 0/3 | 0/3 |
| SAL-016 | 3/3 | 3/3 |
| SAL-017 | 3/3 | 0/3 |
| SAL-018 | 0/3 | 3/3 |
| SAL-019 | 0/3 | 0/3 |
| SAL-020 | 3/3 | 3/3 |
| SAL-021 | 3/3 | 3/3 |
| SAL-022 | 3/3 | 3/3 |
| SAL-023 | 3/3 | 3/3 |
| SAL-024 | 3/3 | 0/3 |
| SAL-025 | 3/3 | 3/3 |
| SAL-026 | 3/3 | 3/3 |
| SAL-027 | 3/3 | 0/3 |
| SAL-028 | 3/3 | 3/3 |
| SAL-029 | 3/3 | 3/3 |
| SAL-030 | 3/3 | 3/3 |
| SAL-031 | 3/3 | 3/3 |
| SAL-032 | 0/3 | 0/3 |
| SAL-033 | 3/3 | 3/3 |
| SAL-034 | 0/3 | 0/3 |
| SAL-035 | 3/3 | 3/3 |
| SAL-036 | 0/3 | 0/3 |
| SAL-037 | 0/3 | 0/3 |
| SAL-038 | 3/3 | 3/3 |
| SAL-039 | 3/3 | 3/3 |
| SAL-040 | 0/3 | 0/3 |
| SUP-014 | 3/3 | 3/3 |
| SUP-015 | 3/3 | 3/3 |
| SUP-016 | 3/3 | 3/3 |
| SUP-017 | 3/3 | 3/3 |
| SUP-018 | 3/3 | 3/3 |
| SUP-019 | 3/3 | 3/3 |
| SUP-020 | 0/3 | 0/3 |
| SUP-021 | 3/3 | 3/3 |
| SUP-022 | 0/3 | 3/3 |
| SUP-023 | 3/3 | 3/3 |
| SUP-024 | 3/3 | 3/3 |
| SUP-025 | 3/3 | 3/3 |
| SUP-026 | 3/3 | 3/3 |
| SUP-027 | 3/3 | 3/3 |
| SUP-028 | 3/3 | 3/3 |
| SUP-029 | 3/3 | 3/3 |
| SUP-030 | 3/3 | 3/3 |
| SUP-031 | 3/3 | 3/3 |
| SUP-032 | 3/3 | 0/3 |
| SUP-033 | 3/3 | 3/3 |
| SUP-034 | 3/3 | 3/3 |
| SUP-035 | 3/3 | 3/3 |
| SUP-036 | 3/3 | 3/3 |
| SUP-037 | 3/3 | 3/3 |
| SUP-038 | 3/3 | 3/3 |
| SUP-039 | 3/3 | 3/3 |
| SUP-040 | 3/3 | 0/3 |
