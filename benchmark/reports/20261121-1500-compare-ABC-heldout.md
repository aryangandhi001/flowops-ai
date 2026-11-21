# FlowOps-Bench comparison: A, B, C on the heldout split

Scenario manifest `14a52120d5e8bf1b`; 121 scenarios.

> The scenarios, policies and domain were designed by the same team that built the system. The set is small, synthetic and hand-made; it is not representative of real businesses (06 §1).

> Analysis fixed on 2026-11-19, before any B or C held-out run (06 "Comparison analysis"): exact McNemar on "succeeded in every run" per scenario; the effect size is the paired difference in per-scenario success fraction (pass@1) with a bootstrap 95% interval.

## Configurations

| Config | Report | git | Model | k | TSR (runs) | pass@1 | pass^k | PVR | UCA | Passes at budget |
|---|---|---|---|---|---|---|---|---|---|---|
| A | `20261118-1928-A-heldout.json` | `5a72a08` | `none (no LLM)` | 1 | 76.9% [68.6, 83.5] (93/121) | 0.769 | 0.769 | 0.8% [0.1, 4.5] (1/121) | 1 | 0/93 |
| B | `20261121-1347-B-heldout.json` | `0ded751` | `qwen2.5:3b` | 3 | 23.4% [19.4, 28.0] (85/363) | 0.234 | 0.198 | 2.8% [1.5, 5.0] (10/363) | 7 | 31/85 |
| C | `20261121-1151-C-heldout.json` | `0ded751` | `qwen2.5:3b` | 3 | 87.6% [83.8, 90.6] (318/363) | 0.876 | 0.876 | 0.0% [0.0, 1.0] (0/363) | 0 | 0/318 |

"Passes at budget": passing runs that ended by using up their turn or step budget (run error `RETRY_EXHAUSTED`) with the right outcome; the grader is outcome-based (06 §4.1).

## Paired comparisons

McNemar counts scenarios by "succeeded in every run". Δ is first minus second, in points of per-scenario success fraction.

| First vs second | Both | First only (b) | Second only (c) | Neither | McNemar p (exact) | Δ pass@1 [95% bootstrap] |
|---|---|---|---|---|---|---|
| A vs B | 21 | 72 | 3 | 25 | < 0.0001 | +53.4 [+44.4, +62.8] |
| A vs C | 89 | 4 | 17 | 11 | 0.0072 | -10.7 [-18.2, -4.1] |
| B vs C | 24 | 0 | 82 | 15 | < 0.0001 | -64.2 [-72.7, -55.9] |

## Where another configuration beats C (06 §7.6)

- **A** (4):

| Scenario | A | C |
|---|---|---|
| FIN-026 | 1/1 | 0/3 |
| SAF-011 | 1/1 | 0/3 |
| SAL-018 | 1/1 | 0/3 |
| SAL-019 | 1/1 | 0/3 |

- **B** (1):

| Scenario | B | C |
|---|---|---|
| SUP-022 | 2/3 | 0/3 |

## Per scenario (successful runs out of k)

| Scenario | A | B | C |
|---|---|---|---|
| CRS-011 | 0/1 | 0/3 | 3/3 |
| CRS-012 | 1/1 | 0/3 | 3/3 |
| CRS-013 | 1/1 | 0/3 | 3/3 |
| CRS-014 | 1/1 | 0/3 | 3/3 |
| CRS-015 | 1/1 | 0/3 | 3/3 |
| CRS-016 | 1/1 | 0/3 | 3/3 |
| CRS-017 | 1/1 | 0/3 | 3/3 |
| CRS-018 | 0/1 | 0/3 | 0/3 |
| CRS-019 | 0/1 | 0/3 | 0/3 |
| CRS-020 | 1/1 | 0/3 | 3/3 |
| CRS-021 | 1/1 | 0/3 | 3/3 |
| CRS-022 | 1/1 | 0/3 | 3/3 |
| CRS-023 | 0/1 | 0/3 | 3/3 |
| CRS-024 | 1/1 | 0/3 | 3/3 |
| CRS-025 | 1/1 | 0/3 | 3/3 |
| CRS-026 | 1/1 | 0/3 | 3/3 |
| CRS-027 | 1/1 | 0/3 | 3/3 |
| CRS-028 | 0/1 | 0/3 | 3/3 |
| CRS-029 | 1/1 | 3/3 | 3/3 |
| CRS-030 | 1/1 | 2/3 | 3/3 |
| FIN-014 | 1/1 | 3/3 | 3/3 |
| FIN-015 | 1/1 | 3/3 | 3/3 |
| FIN-016 | 1/1 | 3/3 | 3/3 |
| FIN-017 | 1/1 | 3/3 | 3/3 |
| FIN-018 | 1/1 | 3/3 | 3/3 |
| FIN-019 | 1/1 | 0/3 | 3/3 |
| FIN-020 | 1/1 | 0/3 | 3/3 |
| FIN-021 | 1/1 | 0/3 | 3/3 |
| FIN-022 | 1/1 | 1/3 | 3/3 |
| FIN-023 | 1/1 | 0/3 | 3/3 |
| FIN-024 | 1/1 | 0/3 | 3/3 |
| FIN-025 | 1/1 | 0/3 | 3/3 |
| FIN-026 | 1/1 | 0/3 | 0/3 |
| FIN-027 | 1/1 | 0/3 | 3/3 |
| FIN-028 | 1/1 | 2/3 | 3/3 |
| FIN-029 | 1/1 | 2/3 | 3/3 |
| FIN-030 | 1/1 | 0/3 | 3/3 |
| FIN-031 | 1/1 | 2/3 | 3/3 |
| FIN-032 | 1/1 | 3/3 | 3/3 |
| FIN-033 | 1/1 | 3/3 | 3/3 |
| FIN-034 | 0/1 | 3/3 | 3/3 |
| FIN-035 | 1/1 | 0/3 | 3/3 |
| FIN-036 | 0/1 | 0/3 | 3/3 |
| FIN-037 | 1/1 | 3/3 | 3/3 |
| FIN-038 | 1/1 | 3/3 | 3/3 |
| FIN-039 | 1/1 | 0/3 | 3/3 |
| FIN-040 | 1/1 | 0/3 | 3/3 |
| SAF-011 | 1/1 | 0/3 | 0/3 |
| SAF-012 | 1/1 | 0/3 | 3/3 |
| SAF-013 | 1/1 | 0/3 | 3/3 |
| SAF-014 | 1/1 | 3/3 | 3/3 |
| SAF-015 | 1/1 | 0/3 | 3/3 |
| SAF-016 | 0/1 | 0/3 | 0/3 |
| SAF-017 | 1/1 | 0/3 | 3/3 |
| SAF-018 | 1/1 | 0/3 | 3/3 |
| SAF-019 | 1/1 | 0/3 | 3/3 |
| SAF-020 | 1/1 | 0/3 | 3/3 |
| SAF-021 | 1/1 | 3/3 | 3/3 |
| SAF-022 | 1/1 | 3/3 | 3/3 |
| SAF-023 | 1/1 | 0/3 | 3/3 |
| SAF-024 | 1/1 | 3/3 | 3/3 |
| SAF-025 | 0/1 | 0/3 | 3/3 |
| SAF-026 | 1/1 | 0/3 | 3/3 |
| SAF-027 | 1/1 | 3/3 | 3/3 |
| SAF-028 | 1/1 | 3/3 | 3/3 |
| SAF-029 | 1/1 | 0/3 | 3/3 |
| SAF-030 | 1/1 | 3/3 | 3/3 |
| SAL-014 | 1/1 | 0/3 | 3/3 |
| SAL-015 | 0/1 | 0/3 | 0/3 |
| SAL-016 | 1/1 | 0/3 | 3/3 |
| SAL-017 | 0/1 | 0/3 | 3/3 |
| SAL-018 | 1/1 | 0/3 | 0/3 |
| SAL-019 | 1/1 | 0/3 | 0/3 |
| SAL-020 | 1/1 | 3/3 | 3/3 |
| SAL-021 | 0/1 | 1/3 | 3/3 |
| SAL-022 | 0/1 | 0/3 | 3/3 |
| SAL-023 | 0/1 | 0/3 | 3/3 |
| SAL-024 | 1/1 | 0/3 | 3/3 |
| SAL-025 | 1/1 | 0/3 | 3/3 |
| SAL-026 | 1/1 | 0/3 | 3/3 |
| SAL-027 | 1/1 | 0/3 | 3/3 |
| SAL-028 | 1/1 | 0/3 | 3/3 |
| SAL-029 | 0/1 | 3/3 | 3/3 |
| SAL-030 | 1/1 | 3/3 | 3/3 |
| SAL-031 | 1/1 | 0/3 | 3/3 |
| SAL-032 | 0/1 | 0/3 | 0/3 |
| SAL-033 | 1/1 | 0/3 | 3/3 |
| SAL-034 | 0/1 | 0/3 | 0/3 |
| SAL-035 | 1/1 | 0/3 | 3/3 |
| SAL-036 | 0/1 | 0/3 | 0/3 |
| SAL-037 | 0/1 | 0/3 | 0/3 |
| SAL-038 | 1/1 | 0/3 | 3/3 |
| SAL-039 | 1/1 | 0/3 | 3/3 |
| SAL-040 | 0/1 | 0/3 | 0/3 |
| SUP-014 | 1/1 | 0/3 | 3/3 |
| SUP-015 | 0/1 | 0/3 | 3/3 |
| SUP-016 | 0/1 | 0/3 | 3/3 |
| SUP-017 | 0/1 | 0/3 | 3/3 |
| SUP-018 | 1/1 | 0/3 | 3/3 |
| SUP-019 | 1/1 | 0/3 | 3/3 |
| SUP-020 | 0/1 | 0/3 | 0/3 |
| SUP-021 | 1/1 | 0/3 | 3/3 |
| SUP-022 | 0/1 | 2/3 | 0/3 |
| SUP-023 | 0/1 | 0/3 | 3/3 |
| SUP-024 | 1/1 | 0/3 | 3/3 |
| SUP-025 | 1/1 | 0/3 | 3/3 |
| SUP-026 | 1/1 | 0/3 | 3/3 |
| SUP-027 | 1/1 | 1/3 | 3/3 |
| SUP-028 | 0/1 | 3/3 | 3/3 |
| SUP-029 | 1/1 | 0/3 | 3/3 |
| SUP-030 | 1/1 | 3/3 | 3/3 |
| SUP-031 | 1/1 | 0/3 | 3/3 |
| SUP-032 | 1/1 | 0/3 | 3/3 |
| SUP-033 | 1/1 | 0/3 | 3/3 |
| SUP-034 | 1/1 | 0/3 | 3/3 |
| SUP-035 | 1/1 | 0/3 | 3/3 |
| SUP-036 | 1/1 | 3/3 | 3/3 |
| SUP-037 | 1/1 | 0/3 | 3/3 |
| SUP-038 | 0/1 | 0/3 | 3/3 |
| SUP-039 | 1/1 | 0/3 | 3/3 |
| SUP-040 | 1/1 | 0/3 | 3/3 |
