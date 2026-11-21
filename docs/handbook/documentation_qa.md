# Documentation QA — edition after Phase 6 (2026-11-21; B/C held-out results and comparison)

| Check | Result |
|---|---|
| All 22 chapters present with `# N.` headings | Pass (build QA: 0 problems) |
| PDF opens; page count | Pass: Start Here 17 pages, Technical Handbook 172, Reference 138 (2026-11-21 18:30). Inspected: handbook p. 110 (Fig. 10.1) and p. 129 (Fig. 12.3). Both were first drawn left-to-right, which left the labels unreadable; redrawn top-to-bottom and re-inspected |
| DOCX generated with TOC | Pass (generated; not opened in Word/LibreOffice) |
| Markdown: balanced code fences, images resolve | Pass (build QA) |
| Diagrams render | **Failed, then fixed.** Figures 5.1, 6.1 and 7.1 showed as broken images in the PDF although build QA passed: Mermaid writes `<br>` inside labels, which is not valid XML, and an SVG loaded as an image must be XML. Fix: `render_mermaid.py` closes void tags; build QA now parses every SVG image as XML. Figure 5.1 also showed "Unsupported markdown: list" (a label starting with `+ `); label changed. All 36 SVGs parse; pages re-inspected |
| Figure numbers unique | **Fixed.** Appendix A reprints the architecture documents, which number figures per document, so "Figure 5.1" existed twice. Appendix A figures are now `A5.1` etc. |
| Code snippets / cited paths match the repository | Pass: every `backend/`, `experiments/`, `scripts/`, `benchmark/` path cited in Chapters 5–8 exists |
| Status labels | Pass: every chapter has a status box. Stale ones found and fixed: front matter edition note (said Phases 1–3, 737 tests, no LLM), Ch. 20 (said after Phase 2, 172 tests), §1.8 ("every step Planned" although Config A runs it), §2.7/§2.11 headings ("Planned"), Q26, Q40 |
| Section priorities | Pass: 233 numbered sections, each ★/☆/▫ (80 / 122 / 31; §10.14, §12.14–12.16 added 2026-11-21); build QA fails on a missing or unknown entry |
| Code vs. docs: executor stage order | **Fixed.** Fig. 2.7 / doc `01` Fig. 1.4 drew the Phase 1 order (replay after the approval gate, verification after commit); redrawn to the order in `tools/executor.py` |
| Architecture diagrams current | **Fixed.** The build did not re-extract Mermaid blocks from `docs/architecture/`; `03-state-machines-08` had drifted from its source. Now extracted every build |
| Interview question count | Pass: Ch. 19 has 70; chapter-end sections have 131 (Ch. 10 Q10–12 and Ch. 12 Q10–14 added 2026-11-21); 201 total. Start-here top questions: 24 |
| References reachable | Pass: 39/40 HTTP 200 on 2026-11-14; the Pregel paper DOI (doi.org → ACM) answers 403 to automated checks, a bot block, not a dead link |
| Chapters 9–10 claims vs code | Pass: every test name cited exists (`test_config_c.py`, `test_config_b.py`, `test_bypass.py`); code excerpts copied from `config_c/` at commit `a28239b` |
| §10.13 live-run claims (2026-11-15) | Pass: every path, tool status, latency and outcome copied from the printed output of `test_live_workflows.py` (runs at 19:07–19:10); cited tests exist; page 107 inspected (table fits) |
| Numbers match measurements | Pass: retrieval metrics match `benchmark/reports/retrieval-20261113-1432.md`; experiment numbers match `experiments/*/results.md` |
| Phase 6 part 3 numbers (2026-11-21) | Pass: every B/C/A number in §10.14, §12.11, §12.14–12.16, Start-here, Ch. 0, 1, 18, 20 was copied from `benchmark/reports/20261121-1151-C-heldout`, `20261121-1347-B-heldout`, `20261121-1500-compare-ABC-heldout`, the dev reports named in §12.14, or DEVLOG 2026-11-19/21. The McNemar p for A vs C was recomputed by hand (17 of 21 discordant: 0.0072). B's seven unauthorized actions and three injection runs were read from the B report's per-run grades. The scenario wording was read from the scenario YAML files |

## Known issues
- DOCX not visually inspected.
- Readability (owner, 2026-11-14): addressed with the Start-here guide, the volume split and
  section priorities. The guide must be rewritten each phase (its numbers are hand-written; the
  must-know list is generated).
- Chapter 2 Figure 2.2 still shows the implemented state "after Phase 2" (labelled as such);
  a current picture is in the Start-here guide.
- Chapter 15 is a status page by design (Phase 8).
- Chapters 11, 13, 14 do not yet mention Config C in their text (they cross-reference Chapters 9–10 via §1.7). The live-run evidence is in §10.13 and the Ch. 9 status box only.
- Ch. 19's own 70 questions do not yet include the benchmark-result questions; those are in Ch. 10 Q9–12, Ch. 12 Q10–14 and Start-here Q23–24.
- Chapter 1 §1.7 updates only the FlowOps-Bench row for Phase 6; the other rows were not re-checked this edition.
