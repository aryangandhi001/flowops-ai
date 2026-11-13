"""Load policy prose into ``policy_documents`` / ``policy_chunks``.

Run: ``python -m app.retrieval.ingest [--test] [--embed]``.

Rules (append-only, like structured policies):

* ``(slug, version)`` already stored with the same content hash → nothing to do (idempotent).
* Same ``(slug, version)`` but different content → refused: the text changed without a version
  bump, which would make earlier citations point at words that no longer exist.
* New version → a new document row with its own chunks. Search uses the latest version.

Embeddings are optional at ingest time; :func:`embed_missing` fills them later, so documents can
be searched by full text before any embedding model is installed.
"""

import argparse
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import PolicyChunk, PolicyDocument
from app.retrieval.documents import DEFAULT_DIR, PolicyDoc, load_directory
from app.retrieval.embeddings import Embedder


class VersionConflict(Exception):
    pass


@dataclass(frozen=True)
class IngestReport:
    added: list[str]
    unchanged: list[str]
    chunks_added: int


def ingest(session: Session, docs: list[PolicyDoc]) -> IngestReport:
    added: list[str] = []
    unchanged: list[str] = []
    chunks = 0
    for doc in docs:
        existing = session.scalar(select(PolicyDocument).where(
            PolicyDocument.slug == doc.slug, PolicyDocument.version == doc.version))
        if existing is not None:
            if existing.content_hash != doc.content_hash:
                raise VersionConflict(f"{doc.slug} v{doc.version} changed without a version "
                                      "bump; increase 'version' in its front matter")
            unchanged.append(f"{doc.slug}@{doc.version}")
            continue
        row = PolicyDocument(slug=doc.slug, version=doc.version, title=doc.title,
                             domain=doc.domain, trust_level=doc.trust_level,
                             content_hash=doc.content_hash, source_path=doc.source_path)
        session.add(row)
        session.flush()
        session.add_all(PolicyChunk(document_id=row.id, chunk_index=c.index,
                                    heading_path=c.heading_path, text=c.text,
                                    token_count=c.token_count) for c in doc.chunks)
        chunks += len(doc.chunks)
        added.append(f"{doc.slug}@{doc.version}")
    session.flush()
    return IngestReport(added, unchanged, chunks)


def embed_missing(session: Session, embedder: Embedder, *, batch: int = 64) -> int:
    """Embed every chunk that has no vector yet. Returns how many were embedded."""
    done = 0
    while True:
        rows = session.scalars(select(PolicyChunk).where(PolicyChunk.embedding.is_(None))
                               .order_by(PolicyChunk.id).limit(batch)).all()
        if not rows:
            return done
        for row, vector in zip(rows, embedder.embed([r.text for r in rows]), strict=True):
            row.embedding = vector
        session.flush()
        done += len(rows)


def main() -> None:
    from app.core.config import get_settings
    from app.database.session import get_engine, make_session_factory
    from app.retrieval.embeddings import OpenAICompatibleEmbedder

    parser = argparse.ArgumentParser(description="Ingest policy prose")
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    parser.add_argument("--test", action="store_true", help="use the test database")
    parser.add_argument("--embed", action="store_true",
                        help="embed chunks without vectors (needs FLOWOPS_EMBEDDING_* settings)")
    args = parser.parse_args()
    settings = get_settings()
    with make_session_factory(get_engine("app", test=args.test))() as session:
        report = ingest(session, load_directory(args.dir))
        print(f"added {len(report.added)} document(s), {report.chunks_added} chunk(s); "
              f"unchanged {len(report.unchanged)}")
        if args.embed:
            embedder = OpenAICompatibleEmbedder(base_url=settings.embedding_base_url,
                                                model=settings.embedding_model)
            print(f"embedded {embed_missing(session, embedder)} chunk(s) with {embedder.name}")
        session.commit()


if __name__ == "__main__":
    main()
