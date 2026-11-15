# Documentation QA — edition after Phase 5 (2026-11-15; live run added)

| Check | Result |
|---|---|
| All 22 chapters present with `# N.` headings | Pass (build QA: 0 problems) |
| PDF opens; page count | Pass: Start Here 16 pages, Technical Handbook 157, Reference 117 (2026-11-14 11:01). Inspected: handbook p. 96 (Fig. 9.1), earlier p. 2 (TOC marks), p. 22 (Fig. 2.7), guide p. 6; running header names each volume |
| DOCX generated with TOC | Pass (generated; not opened in Word/LibreOffice) |
| Markdown: balanced code fences, images resolve | Pass (build QA) |
| Diagrams render | **Failed, then fixed.** Figures 5.1, 6.1 and 7.1 showed as broken images in the PDF although build QA passed: Mermaid writes `<br>` inside labels, which is not valid XML, and an SVG loaded as an image must be XML. Fix: `render_mermaid.py` closes void tags; build QA now parses every SVG image as XML. Figure 5.1 also showed "Unsupported markdown: list" (a label starting with `+ `); label changed. All 36 SVGs parse; pages re-inspected |
| Figure numbers unique | **Fixed.** Appendix A reprints the architecture documents, which number figures per document, so "Figure 5.1" existed twice. Appendix A figures are now `A5.1` etc. |
| Code snippets / cited paths match the repository | Pass: every `backend/`, `experiments/`, `scripts/`, `benchmark/` path cited in Chapters 5–8 exists |
| Status labels | Pass: every chapter has a status box. Stale ones found and fixed: front matter edition note (said Phases 1–3, 737 tests, no LLM), Ch. 20 (said after Phase 2, 172 tests), §1.8 ("every step Planned" although Config A runs it), §2.7/§2.11 headings ("Planned"), Q26, Q40 |
| Section priorities | Pass: 228 numbered sections, each ★/☆/▫ (75 / 122 / 31; §10.13 added 2026-11-15); build QA fails on a missing or unknown entry |
| Code vs. docs: executor stage order | **Fixed.** Fig. 2.7 / doc `01` Fig. 1.4 drew the Phase 1 order (replay after the approval gate, verification after commit); redrawn to the order in `tools/executor.py` |
| Architecture diagrams current | **Fixed.** The build did not re-extract Mermaid blocks from `docs/architecture/`; `03-state-machines-08` had drifted from its source. Now extracted every build |
| Interview question count | Pass: Ch. 19 has 70; chapter-end sections have 123 (Ch. 1–14, 16–18; Ch. 10 Q9 added 2026-11-15); 193 total |
| References reachable | Pass: 39/40 HTTP 200 on 2026-11-14; the Pregel paper DOI (doi.org → ACM) answers 403 to automated checks, a bot block, not a dead link |
| Chapters 9–10 claims vs code | Pass: every test name cited exists (`test_config_c.py`, `test_config_b.py`, `test_bypass.py`); code excerpts copied from `config_c/` at commit `a28239b` |
| §10.13 live-run claims (2026-11-15) | Pass: every path, tool status, latency and outcome copied from the printed output of `test_live_workflows.py` (runs at 19:07–19:10); cited tests exist; page 107 inspected (table fits) |
| Numbers match measurements | Pass: retrieval metrics match `benchmark/reports/retrieval-20261113-1432.md`; experiment numbers match `experiments/*/results.md` |

## Known issues
- DOCX not visually inspected.
- Readability (owner, 2026-11-14): addressed with the Start-here guide, the volume split and
  section priorities. The guide must be rewritten each phase (its numbers are hand-written; the
  must-know list is generated).
- Chapter 2 Figure 2.2 still shows the implemented state "after Phase 2" (labelled as such);
  a current picture is in the Start-here guide.
- Chapter 15 is a status page by design (Phase 8).
- Chapters 11, 13, 14 do not yet mention Config C in their text (they cross-reference Chapters 9–10 via §1.7). The live-run evidence is in §10.13 and the Ch. 9 status box only.
- Ch. 19's count (70) and the Start-here top-20 do not yet include the live-run question (it is Ch. 10 Q9).
