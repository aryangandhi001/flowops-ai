# Documentation QA — edition after Phase 4 (2026-11-14)

| Check | Result |
|---|---|
| All 22 chapters present with `# N.` headings | Pass (build QA: 0 problems) |
| PDF opens; page count | Pass: 252 pages (about 125 of them chapters, about 110 appendices); pages 61, 62, 69, 72 inspected |
| DOCX generated with TOC | Pass (generated; not opened in Word/LibreOffice) |
| Markdown: balanced code fences, images resolve | Pass (build QA) |
| Diagrams render | **Failed, then fixed.** Figures 5.1, 6.1 and 7.1 showed as broken images in the PDF although build QA passed: Mermaid writes `<br>` inside labels, which is not valid XML, and an SVG loaded as an image must be XML. Fix: `render_mermaid.py` closes void tags; build QA now parses every SVG image as XML. Figure 5.1 also showed "Unsupported markdown: list" (a label starting with `+ `); label changed. All 36 SVGs parse; pages re-inspected |
| Figure numbers unique | **Fixed.** Appendix A reprints the architecture documents, which number figures per document, so "Figure 5.1" existed twice. Appendix A figures are now `A5.1` etc. |
| Code snippets / cited paths match the repository | Pass: every `backend/`, `experiments/`, `scripts/`, `benchmark/` path cited in Chapters 5–8 exists |
| Status labels | Pass: every chapter has a status box |
| Interview question count | Pass: Ch. 19 has 64; per-chapter sections have 105 (Ch. 1–8, 11–14, 16–18); 169 total as stated |
| References reachable | Pass: 37/37 HTTP 200 on 2026-11-14 |
| Numbers match measurements | Pass: retrieval metrics match `benchmark/reports/retrieval-20261113-1432.md`; experiment numbers match `experiments/*/results.md` |

## Known issues
- DOCX not visually inspected.
- Length: the PDF is 252 pages and will grow. About 45% is appendices (architecture docs in full,
  DB catalog, test inventory, dev log) that are for lookup, not reading. Owner raised readability
  on 2026-11-14; a reading guide / split is proposed.
- Chapters 9, 10 and 15 are status pages by design (evidence comes from Phases 5 and 8).
