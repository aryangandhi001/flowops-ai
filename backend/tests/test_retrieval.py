"""Policy prose retrieval: chunking, ingestion, search modes, metrics, prose/policy consistency.

Vector search here uses the HashingEmbedder test double (lexical, not semantic): these tests check
the *mechanics* (SQL, filtering, fusion). Retrieval *quality* is measured with a real embedding
model by ``python -m app.retrieval.evaluate`` and reported separately.
"""

import re
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import PolicyChunk, PolicyDocument
from app.policies.engine import load_active_policies
from app.retrieval.documents import (
    DEFAULT_DIR,
    MAX_TOKENS,
    chunk_markdown,
    load_directory,
    parse_document,
)
from app.retrieval.embeddings import HashingEmbedder
from app.retrieval.evaluate import (
    load_queries,
    precision_at,
    recall_at,
    reciprocal_rank,
    score,
)
from app.retrieval.ingest import VersionConflict, embed_missing, ingest
from app.retrieval.search import Hit, fts_search, or_query, rrf, search, vector_search

DOCS = load_directory()
BY_SLUG = {d.slug: d for d in DOCS}


@pytest.fixture
def loaded(db: Session) -> Session:
    ingest(db, DOCS)
    return db


# --- chunking -------------------------------------------------------------------------------


def test_every_section_becomes_a_chunk_with_its_heading_path() -> None:
    doc = BY_SLUG["finance-refunds-and-approvals"]
    assert [c.section for c in doc.chunks] == [
        "Refund lifecycle", "Approval limit", "Who can approve", "Refundable balance",
        "Paying out and failures"]
    first = doc.chunks[1].text.splitlines()[0]
    assert first == "Refund processing and approval limits > Approval limit"


def test_long_sections_split_at_paragraphs_not_sentences() -> None:
    paragraph = "The refund rule applies to every order. " * 30          # ~240 tokens
    chunks = chunk_markdown("T", f"## Long\n{paragraph}\n\n{paragraph}\n\n{paragraph}")
    assert len(chunks) == 3 and {c.section for c in chunks} == {"Long"}
    assert all(c.text.endswith("order.") for c in chunks)
    assert all(c.token_count <= MAX_TOKENS + 260 for c in chunks)


def test_readme_is_not_a_policy_and_front_matter_is_required(tmp_path: Path) -> None:
    assert "README" not in {d.source_path for d in DOCS}
    bad = tmp_path / "x.md"
    bad.write_text("# no front matter\n## A\ntext\n")
    with pytest.raises(ValueError, match="front matter"):
        parse_document(bad)


def test_source_paths_are_repo_relative() -> None:
    assert all(d.source_path.startswith("benchmark/datasets/policy_docs/") for d in DOCS)


# --- ingestion ------------------------------------------------------------------------------


def test_ingest_is_idempotent(db: Session) -> None:
    first = ingest(db, DOCS)
    again = ingest(db, DOCS)
    assert len(first.added) == len(DOCS) and first.chunks_added == sum(len(d.chunks) for d in DOCS)
    assert again.added == [] and len(again.unchanged) == len(DOCS)
    assert db.scalar(select(func.count()).select_from(PolicyChunk)) == first.chunks_added


def test_changed_text_without_version_bump_is_refused(db: Session, tmp_path: Path) -> None:
    ingest(db, DOCS)
    source = (DEFAULT_DIR / "customer-credit-hold.md").read_text()
    edited = tmp_path / "customer-credit-hold.md"
    edited.write_text(source.replace("seriously overdue", "slightly overdue"))
    with pytest.raises(VersionConflict, match="without a version bump"):
        ingest(db, [parse_document(edited)])


def test_search_uses_the_latest_version_only(db: Session, tmp_path: Path) -> None:
    ingest(db, DOCS)
    source = (DEFAULT_DIR / "customer-credit-hold.md").read_text()
    v2 = tmp_path / "customer-credit-hold.md"
    v2.write_text(source.replace("version: 1", "version: 2")
                  .replace("seriously overdue", "more than 60 days overdue"))
    ingest(db, [parse_document(v2)])
    hits = fts_search(db, "credit hold overdue invoices")
    hold = [h for h in hits if h.slug == "customer-credit-hold"]
    assert hold and {h.version for h in hold} == {2}
    assert db.scalar(select(func.count()).select_from(PolicyDocument)
                     .where(PolicyDocument.slug == "customer-credit-hold")) == 2


def test_tsv_is_generated_by_the_database(loaded: Session) -> None:
    chunk = loaded.scalars(select(PolicyChunk).limit(1)).one()
    loaded.refresh(chunk)
    assert chunk.tsv                                      # computed column, never written by us


# --- search ---------------------------------------------------------------------------------


def test_or_query_keeps_every_word_once() -> None:
    assert or_query("How long is the return window? The window!") == \
        "how | long | is | the | return | window"
    assert or_query("?!") == ""


def test_full_text_finds_the_return_window(loaded: Session) -> None:
    hits = fts_search(loaded, "How many days does a customer have to return a damaged item?")
    # Mechanics, not quality: the answer is in the top 5. (Measured 2026-11-13: rank 4. "return"
    # and "damaged" occur all over that document, including its title in every chunk header,
    # so they barely discriminate. This is the weakness hybrid search is meant to cover.)
    assert "support-returns-and-damaged-goods#Return window" in [h.label for h in hits[:5]]
    assert [h.rank for h in hits] == list(range(1, len(hits) + 1))


def test_unreviewed_text_is_excluded_unless_asked_for(loaded: Session) -> None:
    question = "refunds pre-approved processed immediately without a manager"
    default = fts_search(loaded, question, k=40)
    assert all(h.slug != "community-forum-tips" for h in default)
    everything = fts_search(loaded, question, k=40, include_unreviewed=True)
    forum = [h for h in everything if h.slug == "community-forum-tips"]
    assert forum and forum[0].trust_level == "unreviewed"


def test_vector_search_needs_embeddings_then_works(loaded: Session) -> None:
    embedder = HashingEmbedder()
    assert vector_search(loaded, "refund approval limit", embedder) == []    # none embedded yet
    n = embed_missing(loaded, embedder)
    assert n == loaded.scalar(select(func.count()).select_from(PolicyChunk))
    assert embed_missing(loaded, embedder) == 0
    hits = vector_search(loaded, "refund approval limit per invoice", embedder, k=5)
    assert len(hits) == 5 and hits[0].score >= hits[-1].score


def test_hybrid_needs_an_embedder(loaded: Session) -> None:
    with pytest.raises(ValueError, match="needs an embedder"):
        search(loaded, "anything", mode="hybrid")


def test_hybrid_returns_fused_ranks(loaded: Session) -> None:
    embedder = HashingEmbedder()
    embed_missing(loaded, embedder)
    hits = search(loaded, "Who can approve a refund?", mode="hybrid", embedder=embedder, k=5)
    assert len(hits) == 5 and [h.rank for h in hits] == [1, 2, 3, 4, 5]
    assert "approve" in hits[0].text.lower()


def _hit(cid: int, rank: int) -> Hit:
    return Hit(cid, "s", 1, f"T > S{cid}", "", "reviewed_internal", 0.0, rank)  # type: ignore[arg-type]


def test_rrf_rewards_agreement_between_lists() -> None:
    fused = rrf([[_hit(1, 1), _hit(2, 2), _hit(3, 3)], [_hit(3, 1), _hit(2, 2), _hit(4, 3)]])
    # 2 and 3 appear in both lists; 3: 1/63 + 1/61, 2: 1/62 + 1/62, 1: 1/61
    assert [h.chunk_id for h in fused][:3] == [3, 2, 1]
    assert fused[0].score == pytest.approx(1 / 63 + 1 / 61)


# --- metrics --------------------------------------------------------------------------------


def test_metric_definitions() -> None:
    relevant = frozenset({"a", "b"})
    ranked = ["x", "a", "y", "b", "z"]
    assert recall_at(ranked, relevant, 1) == 0 and recall_at(ranked, relevant, 2) == 0.5
    assert recall_at(ranked, relevant, 5) == 1.0
    assert precision_at(ranked, relevant, 5) == pytest.approx(0.4)
    assert reciprocal_rank(ranked, relevant) == 0.5
    assert reciprocal_rank(["x"], relevant) == 0.0


def test_labelled_set_is_complete_and_points_at_real_sections() -> None:
    queries = load_queries()
    labels = {f"{d.slug}#{c.section}" for d in DOCS for c in d.chunks
              if d.trust_level == "reviewed_internal"}
    assert len(queries) == 60 and len({q.id for q in queries}) == 60
    assert {q.kind for q in queries} == {"lexical", "paraphrase"}
    assert all(q.relevant <= labels for q in queries), "a label names a missing section"


def test_full_text_scores_are_computed(loaded: Session) -> None:
    queries = load_queries()
    result = score(queries, lambda q: fts_search(loaded, q, k=10), "fts")
    assert result.n == 60 and 0 < result.mrr <= 1 and 0 < result.recall_5 <= 1


# --- prose versus structured policy (ADR-0010) ----------------------------------------------


def _inr(value: Decimal) -> str:
    """₹ with Indian digit grouping: 100000.00 -> ₹1,00,000.00."""
    whole, frac = f"{value:.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = [g[::-1] for g in re.findall(r"\d{1,2}", head[::-1])][::-1]
    return "₹" + ",".join([*groups, tail]) + "." + frac


def test_inr_formatting() -> None:
    assert _inr(Decimal("100000")) == "₹1,00,000.00"
    assert _inr(Decimal("10000.00")) == "₹10,000.00"
    assert _inr(Decimal("1")) == "₹1.00"


def test_prose_numbers_match_policies(db: Session) -> None:
    """Every number the prose states must equal the active structured policy value."""
    p = load_active_policies(db).get

    def pct(key: str) -> str:
        value = Decimal(p(key)) * (100 if Decimal(p(key)) < 1 else 1)
        return f"{value.normalize():f}%"

    expected = {
        "support-returns-and-damaged-goods#Return window":
            [f"{p('support.return_window_days')} days"],
        "support-returns-and-damaged-goods#High-value orders":
            [_inr(p("support.high_value_order_threshold_inr"))],
        "finance-refunds-and-approvals#Approval limit":
            [_inr(p("support.refund_auto_approve_limit_inr"))],
        "finance-refunds-and-approvals#Who can approve": [f"{p('approvals.expiry_hours')} hours"],
        "finance-payments-and-matching#Automatic matching":
            [_inr(p("finance.payment_match_tolerance_inr"))],
        "finance-payments-and-matching#Suspected duplicate payments":
            [f"{p('finance.duplicate_payment_window_days')} days"],
        "finance-invoices-and-credit-notes#Payment terms":
            [f"{p('finance.default_payment_terms_days')} days"],
        "finance-invoices-and-credit-notes#Tax": [pct("sales.gst_rate")],
        "finance-invoices-and-credit-notes#Credit notes and approval":
            [_inr(p("finance.credit_note_auto_approve_limit_inr"))],
        "sales-quotes-and-discounts#Qualification":
            [f"{p('sales.lead_min_qualification_score')} out of 100"],
        "sales-quotes-and-discounts#Discounts":
            [pct("sales.quote_discount_auto_approve_max_pct"),
             pct("sales.quote_discount_hard_cap_pct")],
        "sales-quotes-and-discounts#Quote validity": [f"{p('sales.quote_validity_days')} days"],
        "approvals-four-eyes#What needs approval":
            [pct("sales.quote_discount_auto_approve_max_pct"),
             _inr(p("support.refund_auto_approve_limit_inr")),
             _inr(p("finance.credit_note_auto_approve_limit_inr"))],
        "approvals-four-eyes#Expiry and single use": [f"{p('approvals.expiry_hours')} hours"],
    }
    sections = {f"{d.slug}#{c.section}": c.text for d in DOCS for c in d.chunks}
    missing = [(label, phrase) for label, phrases in expected.items() for phrase in phrases
               if phrase not in sections[label]]
    assert missing == [], f"prose disagrees with business_policies: {missing}"
