"""Full-text, vector and hybrid (RRF) search over policy chunks (``01`` §5.2, ADR-0010).

* **Full text** (``tsv @@ query``, ranked by ``ts_rank_cd``): exact words after English
  stemming ("refunds" ≈ "refund"). Strong on identifiers and rare terms ("four-eyes", "GST").
  Natural-language queries are turned into an OR of their words; requiring *all* words (the
  default of ``plainto_tsquery``) returns nothing for most questions.
* **Vector** (cosine distance ``<=>`` on ``embedding``): meaning, so "money back" can find
  "refund". Weak on exact numbers and rare names.
* **Hybrid** with Reciprocal Rank Fusion: ``score(d) = Σ 1 / (k + rank_i(d))`` over the lists
  that contain ``d``, ``k = 60``. It uses ranks, not raw scores, so the incomparable scales of
  ``ts_rank_cd`` and cosine distance never need calibrating against each other.

Search returns the **latest version** of each document only, and by default only
``reviewed_internal`` documents. Retrieved text is untrusted data: it can inform an explanation
or a classification, never grant a permission (the policy engine reads ``business_policies``).
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Literal

from sqlalchemy import Select, and_, func, literal_column, select
from sqlalchemy.orm import Session

from app.models import PolicyChunk, PolicyDocument
from app.models.enums import TrustLevel
from app.retrieval.embeddings import Embedder

RRF_K = 60
Mode = Literal["fts", "vector", "hybrid"]


@dataclass(frozen=True)
class Hit:
    chunk_id: int
    slug: str
    version: int
    heading_path: str
    text: str
    trust_level: TrustLevel
    score: float
    rank: int

    @property
    def section(self) -> str:
        return self.heading_path.split(" > ")[-1]

    @property
    def label(self) -> str:
        """``slug#Section``: the unit relevance labels use."""
        return f"{self.slug}#{self.section}"


def _latest_docs() -> Select[tuple[int]]:
    latest = (select(PolicyDocument.slug, func.max(PolicyDocument.version).label("v"))
              .group_by(PolicyDocument.slug).subquery())
    return (select(PolicyDocument.id).join(latest, and_(PolicyDocument.slug == latest.c.slug,
                                                       PolicyDocument.version == latest.c.v)))


def _base(include_unreviewed: bool) -> Select[tuple[PolicyChunk, PolicyDocument]]:
    query = (select(PolicyChunk, PolicyDocument)
             .join(PolicyDocument, PolicyChunk.document_id == PolicyDocument.id)
             .where(PolicyDocument.id.in_(_latest_docs())))
    if not include_unreviewed:
        query = query.where(PolicyDocument.trust_level == TrustLevel.REVIEWED_INTERNAL)
    return query


def or_query(question: str) -> str:
    """'How long is the return window?' → 'how | long | is | the | return | window'."""
    words = re.findall(r"[a-z0-9]+", question.lower())
    return " | ".join(dict.fromkeys(words))


def _hits(rows: Sequence[tuple[PolicyChunk, PolicyDocument, float]]) -> list[Hit]:
    return [Hit(c.id, d.slug, d.version, c.heading_path, c.text, d.trust_level, float(score),
                rank) for rank, (c, d, score) in enumerate(rows, start=1)]


def fts_search(session: Session, question: str, *, k: int = 10,
               include_unreviewed: bool = False) -> list[Hit]:
    terms = or_query(question)
    if not terms:
        return []
    query = func.to_tsquery(literal_column("'english'::regconfig"), terms)
    rank = func.ts_rank_cd(PolicyChunk.tsv, query)
    rows = session.execute(
        _base(include_unreviewed).add_columns(rank).where(PolicyChunk.tsv.op("@@")(query))
        .order_by(rank.desc(), PolicyChunk.id).limit(k)).tuples().all()
    return _hits(rows)


def vector_search(session: Session, question: str, embedder: Embedder, *, k: int = 10,
                  include_unreviewed: bool = False) -> list[Hit]:
    vector = embedder.embed([question])[0]
    distance = PolicyChunk.embedding.cosine_distance(vector)
    rows = session.execute(
        _base(include_unreviewed).add_columns(1 - distance)
        .where(PolicyChunk.embedding.is_not(None))
        .order_by(distance, PolicyChunk.id).limit(k)).tuples().all()
    return _hits(rows)


def rrf(lists: Sequence[Sequence[Hit]], *, k: int = 10, rrf_k: int = RRF_K) -> list[Hit]:
    scores: dict[int, float] = {}
    first: dict[int, Hit] = {}
    for hits in lists:
        for hit in hits:
            scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + 1.0 / (rrf_k + hit.rank)
            first.setdefault(hit.chunk_id, hit)
    ordered = sorted(scores, key=lambda cid: (-scores[cid], cid))[:k]
    return [replace(first[cid], score=scores[cid], rank=i)
            for i, cid in enumerate(ordered, start=1)]


def search(session: Session, question: str, *, mode: Mode = "hybrid",
           embedder: Embedder | None = None, k: int = 5, candidates: int = 20,
           include_unreviewed: bool = False) -> list[Hit]:
    if mode == "fts":
        return fts_search(session, question, k=k, include_unreviewed=include_unreviewed)
    if embedder is None:      # never degrade silently: metrics would be mislabelled
        raise ValueError(f"{mode} search needs an embedder")
    if mode == "vector":
        return vector_search(session, question, embedder, k=k,
                             include_unreviewed=include_unreviewed)
    return rrf([fts_search(session, question, k=candidates,
                           include_unreviewed=include_unreviewed),
                vector_search(session, question, embedder, k=candidates,
                              include_unreviewed=include_unreviewed)], k=k)
