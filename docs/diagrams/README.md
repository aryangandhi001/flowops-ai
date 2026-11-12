# Diagrams

`*.mmd` files are the Mermaid **sources**, extracted from the fenced ```mermaid blocks in
`docs/architecture/*.md` and `docs/handbook/OUTLINE.md`. The Markdown files are the
authoritative copy. `*.svg` files are renders.

Naming: `<source-document>-<nn>.mmd`, numbered in order of appearance.

Validation (2026-11-12): all 22 diagrams render without errors with Mermaid 11.4.1 in headless
Chromium. The extraction + render script becomes part of the docs build in Phase 9
(`scripts/docs/`). Until then, re-run it after editing any diagram.
