"""Policy prose: parse Markdown documents and split them into chunks (``02`` §policy_chunks).

Chunking strategy, and why:

* **Split on headings first.** The documents are written as one rule per section, so a section is
  the natural unit of meaning; cutting inside a rule would separate a threshold from its
  condition.
* **Then by paragraph** only if a section exceeds ``MAX_TOKENS``, never mid-sentence.
* **Prefix each chunk with its heading path** ("Refund processing and approval limits > Approval
  limit"). A chunk that says "Above that, a finance manager must approve" is ambiguous on its
  own; the heading says what "that" is, for both full-text and vector search. This is often
  called a contextual chunk header.

``token_count`` is an *approximation* (words and punctuation marks), good enough to size chunks;
the tokenization experiment (``experiments/``) compares it with real model tokenizers.
"""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from app.models.enums import PolicyDomain, TrustLevel

MAX_TOKENS = 220
_FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.DOTALL)
_HEADING = re.compile(r"^(#{1,3})\s+(.*\S)\s*$")
_TOKEN = re.compile(r"\w+|[^\w\s]")


def approx_tokens(text: str) -> int:
    return len(_TOKEN.findall(text))


@dataclass(frozen=True)
class Chunk:
    index: int
    heading_path: str
    section: str          # the last heading: the unit relevance labels refer to
    text: str             # heading path + body; what is indexed and embedded
    token_count: int


@dataclass(frozen=True)
class PolicyDoc:
    slug: str
    version: int
    title: str
    domain: PolicyDomain
    trust_level: TrustLevel
    content_hash: str
    source_path: str
    chunks: tuple[Chunk, ...]


def _split_long(body: str) -> list[str]:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    parts: list[str] = []
    current: list[str] = []
    for paragraph in paragraphs:
        if current and approx_tokens("\n\n".join([*current, paragraph])) > MAX_TOKENS:
            parts.append("\n\n".join(current))
            current = []
        current.append(paragraph)
    if current:
        parts.append("\n\n".join(current))
    return parts


def chunk_markdown(title: str, body: str) -> tuple[Chunk, ...]:
    sections: list[tuple[str, list[str]]] = []
    for line in body.splitlines():
        match = _HEADING.match(line)
        if match and len(match.group(1)) >= 2:
            sections.append((match.group(2), []))
        elif match:                      # the "# Title" line repeats the front matter
            continue
        elif sections:
            sections[-1][1].append(line)
    chunks: list[Chunk] = []
    for section, lines in sections:
        text = "\n".join(lines).strip()
        if not text:
            continue
        path = f"{title} > {section}"
        for part in _split_long(text):
            full = f"{path}\n\n{part}"
            chunks.append(Chunk(len(chunks), path[:300], section, full, approx_tokens(full)))
    return tuple(chunks)


def parse_document(path: Path, root: Path | None = None) -> PolicyDoc:
    raw = path.read_text(encoding="utf-8")
    match = _FRONT_MATTER.match(raw)
    if match is None:
        raise ValueError(f"{path.name}: missing front matter")
    meta = {k.strip(): v.strip() for k, v in
            (line.split(":", 1) for line in match.group(1).splitlines() if ":" in line)}
    missing = {"slug", "version", "title", "domain", "trust_level"} - meta.keys()
    if missing:
        raise ValueError(f"{path.name}: front matter lacks {sorted(missing)}")
    chunks = chunk_markdown(meta["title"], match.group(2))
    if not chunks:
        raise ValueError(f"{path.name}: no sections")
    source = path.relative_to(root) if root else path
    return PolicyDoc(
        slug=meta["slug"], version=int(meta["version"]), title=meta["title"],
        domain=PolicyDomain(meta["domain"]), trust_level=TrustLevel(meta["trust_level"]),
        content_hash=hashlib.sha256(raw.encode()).hexdigest(), source_path=str(source),
        chunks=chunks)


REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DIR = REPO_ROOT / "benchmark" / "datasets" / "policy_docs"


def load_directory(directory: Path = DEFAULT_DIR, root: Path = REPO_ROOT) -> list[PolicyDoc]:
    """Every ``*.md`` except the README; ``source_path`` is stored relative to ``root``."""
    return [parse_document(p, root if p.resolve().is_relative_to(root) else None)
            for p in sorted(directory.glob("*.md")) if p.name != "README.md"]
