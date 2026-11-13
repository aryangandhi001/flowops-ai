"""Retrieval metrics over the labelled set: ``python -m app.retrieval.evaluate``.

For a query with relevant section set R and ranked results r_1..r_n (``06`` §4.11):

* **Recall@k** = |{sections of R found in r_1..r_k}| / |R|: did we find what answers it?
* **Precision@k** = |{i ≤ k : r_i ∈ R}| / k: how much of what we show is on topic? With one
  relevant section per query and k = 5, the best possible value is often 0.2 or 0.4, so read it
  relative to the other methods, not as an absolute grade.
* **MRR** = mean over queries of 1 / rank of the first relevant result (0 if none in the top
  ``max_k``): how high the first useful chunk appears.

Relevance is judged per *section* (``slug#Section``), the unit the documents are written in.
Results are written to ``benchmark/reports/`` exactly as measured, with the embedder named.
"""

import argparse
import datetime as dt
import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import yaml
from sqlalchemy.orm import Session

from app.retrieval.documents import REPO_ROOT
from app.retrieval.embeddings import Embedder
from app.retrieval.search import Hit, Mode, search

QUERIES = REPO_ROOT / "benchmark" / "datasets" / "retrieval_queries.yaml"
REPORTS = REPO_ROOT / "benchmark" / "reports"


@dataclass(frozen=True)
class LabelledQuery:
    id: str
    kind: str
    query: str
    relevant: frozenset[str]


def load_queries(path: Path = QUERIES) -> list[LabelledQuery]:
    return [LabelledQuery(q["id"], q["kind"], q["query"], frozenset(q["relevant"]))
            for q in yaml.safe_load(path.read_text(encoding="utf-8"))]


def recall_at(labels: Sequence[str], relevant: frozenset[str], k: int) -> float:
    return len(relevant & set(labels[:k])) / len(relevant)


def precision_at(labels: Sequence[str], relevant: frozenset[str], k: int) -> float:
    return sum(1 for label in labels[:k] if label in relevant) / k


def reciprocal_rank(labels: Sequence[str], relevant: frozenset[str]) -> float:
    return next((1.0 / i for i, label in enumerate(labels, start=1) if label in relevant), 0.0)


@dataclass(frozen=True)
class Scores:
    mode: str
    kind: str
    n: int
    recall_1: float
    recall_3: float
    recall_5: float
    precision_5: float
    mrr: float


def score(queries: Sequence[LabelledQuery], run: Callable[[str], list[Hit]], mode: str,
          kind: str = "all", max_k: int = 10) -> Scores:
    labels = {q.id: [h.label for h in run(q.query)][:max_k] for q in queries}
    mean = statistics.fmean
    return Scores(
        mode, kind, len(queries),
        mean(recall_at(labels[q.id], q.relevant, 1) for q in queries),
        mean(recall_at(labels[q.id], q.relevant, 3) for q in queries),
        mean(recall_at(labels[q.id], q.relevant, 5) for q in queries),
        mean(precision_at(labels[q.id], q.relevant, 5) for q in queries),
        mean(reciprocal_rank(labels[q.id], q.relevant) for q in queries))


def evaluate(session: Session, modes: Sequence[Mode], embedder: Embedder | None,
             queries: Sequence[LabelledQuery]) -> list[Scores]:
    out = []
    for mode in modes:
        cache: dict[str, list[Hit]] = {}

        def run(question: str, mode: Mode = mode, cache: dict[str, list[Hit]] = cache
                ) -> list[Hit]:
            if question not in cache:
                cache[question] = search(session, question, mode=mode, embedder=embedder, k=10)
            return cache[question]

        out.append(score(queries, run, mode))
        for kind in sorted({q.kind for q in queries}):
            out.append(score([q for q in queries if q.kind == kind], run, mode, kind))
    return out


def to_markdown(scores: Sequence[Scores], *, embedder_name: str, n_chunks: int) -> str:
    lines = [f"# Retrieval evaluation, {dt.datetime.now(dt.UTC):%Y-%m-%d %H:%M} UTC", "",
             f"Embedder: {embedder_name}. Chunks searched: {n_chunks}. "
             "Relevance per section; see `app/retrieval/evaluate.py` for definitions.", "",
             "| Method | Queries | n | Recall@1 | Recall@3 | Recall@5 | Precision@5 | MRR |",
             "|---|---|---|---|---|---|---|---|"]
    lines += [f"| {s.mode} | {s.kind} | {s.n} | {s.recall_1:.3f} | {s.recall_3:.3f} | "
              f"{s.recall_5:.3f} | {s.precision_5:.3f} | {s.mrr:.3f} |" for s in scores]
    return "\n".join(lines) + "\n"


def main() -> None:
    from sqlalchemy import func, select

    from app.core.config import get_settings
    from app.database.session import get_engine, make_session_factory
    from app.models import PolicyChunk
    from app.retrieval.embeddings import OpenAICompatibleEmbedder

    parser = argparse.ArgumentParser(description="Evaluate policy retrieval")
    parser.add_argument("--modes", default="fts,vector,hybrid")
    parser.add_argument("--test", action="store_true", help="use the test database")
    parser.add_argument("--write", action="store_true", help="save a report in benchmark/reports")
    args = parser.parse_args()
    modes: list[Mode] = [m for m in ("fts", "vector", "hybrid") if m in args.modes.split(",")]
    settings = get_settings()
    embedder = None
    if any(m != "fts" for m in modes):
        embedder = OpenAICompatibleEmbedder(base_url=settings.embedding_base_url,
                                            model=settings.embedding_model)
    with make_session_factory(get_engine("app", test=args.test))() as session:
        n_chunks = session.scalar(select(func.count()).select_from(PolicyChunk)) or 0
        report = to_markdown(evaluate(session, modes, embedder, load_queries()),
                             embedder_name=embedder.name if embedder else "none (fts only)",
                             n_chunks=n_chunks)
    print(report)
    if args.write:
        REPORTS.mkdir(parents=True, exist_ok=True)
        path = REPORTS / f"retrieval-{dt.datetime.now(dt.UTC):%Y%m%d-%H%M}.md"
        path.write_text(report, encoding="utf-8")
        print(f"wrote {path.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
