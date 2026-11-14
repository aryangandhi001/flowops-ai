# Documentation QA — edition after Phase 4 (2026-11-14)

| Check | Result |
|---|---|
| All 22 chapters present with `# N.` headings | Pass (build QA: 0 problems) |
| PDF opens; page count | Pass: three volumes since 2026-11-14 11:00: Start Here 16 pages, Technical Handbook 142, Reference 115 (was one 252-page PDF). Inspected: guide p. 6 (diagram), handbook p. 2 (TOC with priority marks), p. 22 (Fig. 2.7), p. 61/62/69/72 earlier; running header names each volume |
| DOCX generated with TOC | Pass (generated; not opened in Word/LibreOffice) |
| Markdown: balanced code fences, images resolve | Pass (build QA) |
| Diagrams render | **Failed, then fixed.** Figures 5.1, 6.1 and 7.1 showed as broken images in the PDF although build QA passed: Mermaid writes `<br>` inside labels, which is not valid XML, and an SVG loaded as an image must be XML. Fix: `render_mermaid.py` closes void tags; build QA now parses every SVG image as XML. Figure 5.1 also showed "Unsupported markdown: list" (a label starting with `+ `); label changed. All 36 SVGs parse; pages re-inspected |
| Figure numbers unique | **Fixed.** Appendix A reprints the architecture documents, which number figures per document, so "Figure 5.1" existed twice. Appendix A figures are now `A5.1` etc. |
| Code snippets / cited paths match the repository | Pass: every `backend/`, `experiments/`, `scripts/`, `benchmark/` path cited in Chapters 5–8 exists |
| Status labels | Pass: every chapter has a status box. Stale ones found and fixed: front matter edition note (said Phases 1–3, 737 tests, no LLM), Ch. 20 (said after Phase 2, 172 tests), §1.8 ("every step Planned" although Config A runs it), §2.7/§2.11 headings ("Planned"), Q26, Q40 |
| Section priorities | Pass: 196 numbered sections, each ★/☆/▫ (58 / 108 / 30); build QA fails on a missing or unknown entry |
| Code vs. docs: executor stage order | **Fixed.** Fig. 2.7 / doc `01` Fig. 1.4 drew the Phase 1 order (replay after the approval gate, verification after commit); redrawn to the order in `tools/executor.py` |
| Architecture diagrams current | **Fixed.** The build did not re-extract Mermaid blocks from `docs/architecture/`; `03-state-machines-08` had drifted from its source. Now extracted every build |
| Interview question count | Pass: Ch. 19 has 64; per-chapter sections have 105 (Ch. 1–8, 11–14, 16–18); 169 total as stated |
| References reachable | Pass: 37/37 HTTP 200 on 2026-11-14 |
| Numbers match measurements | Pass: retrieval metrics match `benchmark/reports/retrieval-20261113-1432.md`; experiment numbers match `experiments/*/results.md` |

## Known issues
- DOCX not visually inspected.
- Readability (owner, 2026-11-14): addressed with the Start-here guide, the volume split and
  section priorities. The guide must be rewritten each phase (its numbers are hand-written; the
  must-know list is generated).
- Chapter 2 Figure 2.2 still shows the implemented state "after Phase 2" (labelled as such);
  a current picture is in the Start-here guide.
- Chapters 9, 10 and 15 are status pages by design (evidence comes from Phases 5 and 8).
