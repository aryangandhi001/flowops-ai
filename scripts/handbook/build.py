"""Build the FlowOps AI handbook: one Markdown file, one DOCX, one PDF.

    python scripts/handbook/build.py            (or: make handbook)

Inputs
    docs/handbook/src/NN-*.md       the 22 chapters (00 = front matter); written phase by phase
    docs/handbook/generated/*.md    reference appendices generated from the real system
    docs/architecture, docs/decisions, docs/DEVLOG.md   included in full as appendices
    docs/diagrams/*.svg             rendered diagrams of the architecture documents
    docs/handbook/diagrams/*.mmd    diagrams written inside chapters (extracted by this script)

Outputs (docs/handbook/). Three volumes, so a reader knows what to read first (owner, 2026-11-14):
    FlowOps_AI_Start_Here.{pdf,md}             ~20 pages: the project, core ideas, reading paths,
                                               the must-know reading list (generated), top questions
    FlowOps_AI_Technical_Handbook.{pdf,docx,md}  front matter + the 22 chapters (the specification's
                                               mandatory deliverable names)
    FlowOps_AI_Reference.{pdf,md}              Appendices A-F: architecture documents, ADRs, DB
                                               catalog, test inventory, dev log, handbook plan
    PDF via pandoc -> HTML -> headless Chromium (Brave); DOCX via pandoc.

Section priorities
    docs/handbook/priorities.txt gives every numbered section M / G / R (must know, good to know,
    reference). The mark is appended to the heading, so it shows in the table of contents; QA
    fails on a numbered section without a priority.

Diagrams in chapters
    A ```mermaid block in src/NN-name.md becomes diagrams/NN-name-KK.mmd (KK = order of
    appearance), is rendered to SVG + PNG, and is replaced by the image in the outputs.
    ``![alt](diagram:01-architecture-03)`` reuses an already rendered diagram by name.

Why HTML -> PDF instead of LaTeX: no TeX installation is needed (several GB), and Chromium
renders the SVG diagrams, the rupee sign and MathML formulas natively.
"""

import datetime as dt
import re
import shutil
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree  # nosec B405 # parses only our own SVGs, see qa()

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render_mermaid  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
DOCS = REPO / "docs"
HB = DOCS / "handbook"
SRC, GEN, OUT, BUILD = HB / "src", HB / "generated", HB, HB / "build"
DIAGRAMS = DOCS / "diagrams"            # architecture-document diagrams
HB_DIAGRAMS = HB / "diagrams"           # chapter diagrams
NAME = "FlowOps_AI_Technical_Handbook"
TITLE = "FlowOps AI — Technical Handbook"
SUBTITLE = ("Architecture, implementation, LLM and agentic-AI engineering, evaluation, "
            "limitations and interview preparation")
REF_NAME, REF_TITLE = "FlowOps_AI_Reference", "FlowOps AI — Reference Volume"
REF_SUBTITLE = ("Appendices A–F: architecture documents, decision records, database catalog, "
                "test inventory, development log")
START_NAME, START_TITLE = "FlowOps_AI_Start_Here", "FlowOps AI — Start Here"
START_SUBTITLE = "What matters, in what order: read this before the handbook"
START_SRC = HB / "start-here.md"
PRIORITIES = HB / "priorities.txt"
MARKS = {"M": "★", "G": "☆", "R": "▫"}
LEVELS = {"M": "Must know", "G": "Good to know", "R": "Reference"}
SECTION = re.compile(r"^## (\d+\.\d+[a-z]?) (.+?)\s*$")

MERMAID_BLOCK = re.compile(r"```mermaid\n(.*?)\n```", re.DOTALL)
DIAGRAM_REF = re.compile(r"\]\(diagram:([A-Za-z0-9_-]+)\)")
FENCE = re.compile(r"^(```|~~~)")
HEADING = re.compile(r"^(#{1,6}) ")
MD_LINK = re.compile(r"\[([^\]]+)\]\((?!https?://|#|/)([^)\s]+\.md)(#[^)]*)?\)")
CHAPTER_FILE = re.compile(r"^(\d\d)-.+\.md$")
# Architecture documents number figures per document ("Figure 5.1" = doc 05); in Appendix A
# they become "Figure A5.1" so they never collide with the chapters' own figure numbers.
ARCH_FIGURE = re.compile(r"\b(Fig(?:ure|\.)) (\d+\.\d+)\b")
EXPECTED_CHAPTERS = 22


def shift_headings(text: str, by: int) -> str:
    """Demote every heading by ``by`` levels, ignoring ``#`` lines inside code fences."""
    out, in_fence = [], False
    for line in text.splitlines():
        if FENCE.match(line):
            in_fence = not in_fence
        elif not in_fence and (m := HEADING.match(line)):
            line = "#" * min(6, len(m.group(1)) + by) + line[len(m.group(1)):]
        out.append(line)
    return "\n".join(out)


def find_diagram(name: str, ext: str) -> Path | None:
    for directory in (HB_DIAGRAMS, DIAGRAMS):
        candidate = directory / f"{name}.{ext}"
        if candidate.exists():
            return candidate
    return None


WARNINGS: list[str] = []


def embed_diagrams(text: str, stem: str, image_ext: str) -> str:
    """Replace the n-th Mermaid block of a document with its rendered image, and resolve
    ``diagram:NAME`` references. A diagram without a rendered image is kept as source text
    and reported."""
    counter = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal counter
        counter += 1
        name = f"{stem}-{counter:02d}"
        image = find_diagram(name, image_ext)
        if image is None:
            WARNINGS.append(f"no rendered diagram {name}.{image_ext}; Mermaid source kept")
            return "```text\n" + match.group(1) + "\n```"
        return f"![]({image})"

    def reference(match: re.Match[str]) -> str:
        image = find_diagram(match.group(1), image_ext)
        if image is None:
            WARNINGS.append(f"diagram:{match.group(1)} not found")
            return "](#missing-diagram)"
        return f"]({image})"

    return DIAGRAM_REF.sub(reference, MERMAID_BLOCK.sub(replace, text))


def include(path: Path, *, shift: int, image_ext: str) -> str:
    text = path.read_text(encoding="utf-8")
    text = embed_diagrams(text, path.stem, image_ext)
    text = MD_LINK.sub(r"\1", text)          # links between repo files are dead inside a PDF
    return shift_headings(text, shift).strip() + "\n"


def chapters() -> list[Path]:
    return sorted(p for p in SRC.glob("*.md") if CHAPTER_FILE.match(p.name))


# --- chapter diagrams -------------------------------------------------------------------------

def extract_diagrams(sources: list[Path], directory: Path) -> None:
    """Write every Mermaid block of every source to <directory>/<stem>-KK.mmd (only if changed),
    and remove stale files left by deleted blocks."""
    directory.mkdir(parents=True, exist_ok=True)
    wanted: set[str] = set()
    for source in sources:
        for k, match in enumerate(MERMAID_BLOCK.finditer(source.read_text("utf-8")), 1):
            mmd = directory / f"{source.stem}-{k:02d}.mmd"
            wanted.add(mmd.stem)
            code = match.group(1) + "\n"
            if not mmd.exists() or mmd.read_text("utf-8") != code:
                mmd.write_text(code, encoding="utf-8")
    for stale in directory.glob("*"):
        if stale.stem not in wanted and stale.suffix in {".mmd", ".svg", ".png"}:
            stale.unlink()


def load_priorities() -> dict[str, str]:
    table: dict[str, str] = {}
    for line in PRIORITIES.read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if fields and not fields[0].startswith("#"):
            if len(fields) < 2 or fields[1] not in MARKS:
                WARNINGS.append(f"priorities.txt: bad line {line!r}")
                continue
            table[fields[0]] = fields[1]
    return table


def sections() -> list[tuple[str, str, Path]]:
    """(number, title, chapter file) of every numbered `## N.M` section, outside code fences."""
    found = []
    for chapter in chapters():
        in_fence = False
        for line in chapter.read_text(encoding="utf-8").splitlines():
            if FENCE.match(line):
                in_fence = not in_fence
            elif not in_fence and (m := SECTION.match(line)):
                found.append((m.group(1), m.group(2), chapter))
    return found


def mark_priorities(text: str, table: dict[str, str]) -> str:
    out, in_fence = [], False
    for line in text.splitlines():
        if FENCE.match(line):
            in_fence = not in_fence
        elif not in_fence and (m := SECTION.match(line)) and m.group(1) in table:
            line = f"{line.rstrip()} {MARKS[table[m.group(1)]]}"
        out.append(line)
    return "\n".join(out) + "\n"


def check_priorities(table: dict[str, str]) -> list[str]:
    numbers = [n for n, _, _ in sections()]
    problems = [f"section {n} has no priority in priorities.txt" for n in numbers if n not in table]
    problems += [f"priorities.txt names {n}, which is not a section" for n in table
                 if n not in numbers]
    return problems


def assemble_core(image_ext: str) -> str:
    table = load_priorities()
    parts = [mark_priorities(include(chapter, shift=0, image_ext=image_ext), table)
             for chapter in chapters()]
    return "\n\n".join(parts) + "\n"


def assemble_reference(image_ext: str) -> str:
    parts: list[str] = [
        "# About this volume\n\n"
        "The appendices of the FlowOps AI Technical Handbook, kept in a separate volume because "
        "they are for looking things up, not for reading through. Chapters refer to them as "
        "Appendix A–F; the letters are the same here.\n"]
    parts.append("# Appendix A — Architecture documents (complete)\n\n"
                 "The eight design documents written in Phase 1 and kept in step with the code "
                 "since. They are included in full: this appendix is the specification the "
                 "chapters refer to as `01`–`08`.\n")
    for doc in sorted((DOCS / "architecture").glob("0*.md")):
        parts.append(ARCH_FIGURE.sub(r"\1 A\2", include(doc, shift=1, image_ext=image_ext)))

    parts.append("# Appendix B — Architecture decision records (complete)\n")
    readme = DOCS / "decisions" / "README.md"
    parts.append(shift_headings(MD_LINK.sub(r"\1", readme.read_text(encoding="utf-8")), 1)
                 .replace("## Architecture Decision Records", "## About these records"))
    for adr in sorted((DOCS / "decisions").glob("ADR-*.md")):
        parts.append(include(adr, shift=1, image_ext=image_ext))

    parts.append("# Appendix C — Database catalog (generated from the live schema)\n")
    parts.append(include(GEN / "db-catalog.md", shift=0, image_ext=image_ext))
    parts.append("# Appendix D — Test inventory (generated from the test suite)\n")
    parts.append(include(GEN / "test-inventory.md", shift=0, image_ext=image_ext))

    parts.append("# Appendix E — Development log (complete)\n\n"
                 "The chronological log kept while building: what was built, what broke, and "
                 "the root cause of each problem.\n")
    devlog = include(DOCS / "DEVLOG.md", shift=1, image_ext=image_ext)
    parts.append(devlog.replace("## Development Log\n", "", 1))

    parts.append("# Appendix F — Handbook plan: phase-to-chapter map\n")
    outline = include(HB / "OUTLINE.md", shift=1, image_ext=image_ext)
    parts.append(outline)
    return "\n\n".join(parts) + "\n"


def must_know_list(table: dict[str, str]) -> str:
    """The generated reading list at the end of the Start-here guide."""
    lines = ["# The must-know reading list (generated)\n",
             "Every section marked ★ in the handbook, in order. Generated from "
             "`docs/handbook/priorities.txt` at build time, so it always matches the handbook. "
             "Reading these is roughly a third of the chapters.\n",
             "| Section | Title |", "|---|---|"]
    count = {k: 0 for k in MARKS}
    for number, title, _ in sections():
        level = table.get(number)
        if level:
            count[level] += 1
        if level == "M":
            lines.append(f"| {number} | {title} |")
    lines.append(f"\n{count['M']} sections are ★ must know, {count['G']} ☆ good to know, "
                 f"{count['R']} ▫ reference.\n")
    return "\n".join(lines) + "\n"


def assemble_start(image_ext: str) -> str:
    text = include(START_SRC, shift=0, image_ext=image_ext)
    return text + "\n\n" + must_know_list(load_priorities())


# --- outputs ----------------------------------------------------------------------------------

def browser() -> str:
    return render_mermaid.browser()


def pandoc(*args: str) -> None:
    # B603, B607: arguments built in this file, no shell; pandoc from the developer's PATH
    subprocess.run(["pandoc", *args], check=True, cwd=REPO)  # nosec B603 B607


PANDOC_INPUT = "gfm+tex_math_dollars+attributes"


def qa(markdown: str, *, core: bool = False) -> list[str]:
    """Structural checks on one assembled volume. Returns a list of problems."""
    problems: list[str] = []
    if core:
        numbers = sorted(int(m.group(1)) for p in chapters()
                         if (m := CHAPTER_FILE.match(p.name)))
        missing = [n for n in range(1, EXPECTED_CHAPTERS + 1) if n not in numbers]
        if missing:
            problems.append(f"chapters missing: {missing}")
        for n in range(1, EXPECTED_CHAPTERS + 1):
            if not re.search(rf"^# {n}\. ", markdown, re.MULTILINE):
                problems.append(f"no top-level heading '# {n}. ...'")
        problems += check_priorities(load_priorities())
    if markdown.count("```") % 2:
        problems.append("odd number of code fences")
    for image in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", markdown):
        if image.startswith(("http", "#")):
            continue
        if not Path(image).exists():
            problems.append(f"image not found: {image}")
        elif image.endswith(".svg"):
            try:                     # a browser shows a non-XML SVG image as a broken icon
                # B314: an SVG this repository drew itself (render_mermaid.py)
                ElementTree.parse(image)  # nosec B314
            except ElementTree.ParseError as exc:
                problems.append(f"SVG is not valid XML: {Path(image).name}: {exc}")
    return problems


def build() -> None:
    if not shutil.which("pandoc"):
        sys.exit("pandoc not found; run `source scripts/env.sh` first")
    BUILD.mkdir(parents=True, exist_ok=True)
    today = dt.date.today().isoformat()

    extract_diagrams([*chapters(), START_SRC], HB_DIAGRAMS)
    extract_diagrams(sorted((DOCS / "architecture").glob("0*.md")), DIAGRAMS)
    render_mermaid.render_directory(HB_DIAGRAMS)
    render_mermaid.render_directory(DIAGRAMS)

    volumes = [
        (START_NAME, START_TITLE, START_SUBTITLE, assemble_start, False, False),
        (NAME, TITLE, SUBTITLE, assemble_core, True, True),
        (REF_NAME, REF_TITLE, REF_SUBTITLE, assemble_reference, False, False),
    ]
    problems: list[str] = []
    for name, title, subtitle, assemble, docx, core in volumes:
        md_svg = assemble("svg")
        problems += [f"{name}: {p}" for p in qa(md_svg, core=core)]
        publish(name, title, subtitle, md_svg, assemble("png") if docx else None, today)
    problems = [f"build: {w}" for w in dict.fromkeys(WARNINGS)] + problems
    print(f"  QA: {len(problems)} problem(s)")
    for problem in problems:
        print(f"    - {problem}")


def publish(name: str, title: str, subtitle: str, md_svg: str, md_png: str | None,
            today: str) -> None:
    meta = ["-M", f"title={title}", "-M", f"subtitle={subtitle}", "-M", f"date={today}",
            "-M", "lang=en"]
    # 1. Markdown (diagram links relative to docs/handbook/, so it reads on GitHub)
    portable = (md_svg.replace(f"({HB_DIAGRAMS}/", "(diagrams/")
                .replace(f"({DIAGRAMS}/", "(../diagrams/"))
    (OUT / f"{name}.md").write_text(f"# {title}\n\n*{subtitle} · built {today}*\n\n" + portable,
                                    encoding="utf-8")

    # 2. PDF: Markdown -> standalone HTML (MathML, TOC, print CSS) -> headless browser
    md_for_html = BUILD / f"{name}.svg.md"
    md_for_html.write_text(md_svg, encoding="utf-8")
    header = BUILD / f"{name}.header.html"       # running header names the volume
    header.write_text(f'<style>@page {{ @top-right {{ content: "{title}"; }} }}</style>\n',
                      encoding="utf-8")
    html = BUILD / f"{name}.html"
    pandoc(str(md_for_html), "-f", PANDOC_INPUT, "-t", "html5", "-s", "--embed-resources",
           "--toc", "--toc-depth=2", "--mathml", "--syntax-highlighting=tango",
           "-c", str(HB / "style.css"), "-H", str(header), *meta, "-o", str(html))
    pdf = OUT / f"{name}.pdf"
    subprocess.run(  # nosec B603 # the found browser, arguments built here, no shell
        [browser(), "--headless", "--disable-gpu", "--no-pdf-header-footer",
         "--virtual-time-budget=20000", f"--print-to-pdf={pdf}", html.as_uri()],
        check=True, capture_output=True, timeout=600)

    # 3. DOCX: same content, PNG diagrams
    outputs = ["md", "pdf"]
    if md_png is not None:
        md_for_docx = BUILD / f"{name}.png.md"
        md_for_docx.write_text(md_png, encoding="utf-8")
        pandoc(str(md_for_docx), "-f", PANDOC_INPUT, "-t", "docx", "--toc", "--toc-depth=2",
               "--syntax-highlighting=tango", *meta, "-o", str(OUT / f"{name}.docx"))
        outputs.append("docx")
    for ext in outputs:
        out = OUT / f"{name}.{ext}"
        print(f"  {out.relative_to(REPO)}  {out.stat().st_size / 1024:,.0f} KB")


if __name__ == "__main__":
    build()
