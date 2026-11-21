# 7. Retrieval-Augmented Generation (RAG)

> **Chapter status.** Written for Phase 4. FlowOps implements the **retrieval half** of RAG:
> ingestion, chunking, embeddings, full-text / vector / hybrid search with metadata filtering, and
> a retrieval evaluation with measured numbers. All of that is **Implemented · Tested**
> (`backend/app/retrieval/`, `tests/test_retrieval.py`). The **generation half**, putting
> retrieved chunks into the `explain` and classification prompts with citations, was planned for
> Phase 5 and **not built**: no workflow imports `app.retrieval` (an import-linter contract keeps
> it that way, because the benchmark comparison relies on it). It is the first post-MVP step. Reranking is **taught as a concept only**; it is not
> implemented. Each section says which is which.

## 7.1 What RAG is and why it is needed

**Definition.** Retrieval-Augmented Generation answers a question in two steps: *retrieve*
passages relevant to the question from a document collection, then *generate* an answer with the
passages placed in the prompt, so the model works from supplied text instead of only from what
it memorised in pretraining.

**Why.** A model's weights are a lossy, frozen snapshot (Chapter 5): they do not contain your
company's policies, they go stale, and when the model does not know something it tends to produce
a fluent guess (a hallucination, §5.13). Retrieval fixes three things: **freshness** (update the
documents, not the model), **specificity** (your SOPs, not the internet's average), and
**traceability** (each statement can cite a chunk a human can read). It is far cheaper than
fine-tuning for knowledge, and fine-tuning is the wrong tool for facts anyway: it changes
behaviour and style more reliably than it adds retrievable knowledge.

**Where RAG fits in FlowOps, and where it does not** (`01` §5.2, ADR-0010). Business rules exist
twice:

| Form | Table | Who reads it | Authority |
|---|---|---|---|
| Structured policy (thresholds, windows, limits) | `business_policies` | the policy engine | **the only authority** |
| Policy prose (human-readable SOP text) | `policy_documents`, `policy_chunks` | retrieval → LLM | explains and classifies; **never grants a permission** |

A refund above ₹10,000 needs approval because `support.refund_auto_approve_limit_inr` says so,
not because a retrieved paragraph says so. Retrieved text can be stale or maliciously edited, so
it can inform an explanation but never a decision. A test keeps the two forms in step
(§7.11).

```mermaid
flowchart LR
  subgraph Offline["Ingestion (offline, python -m app.retrieval.ingest)"]
    MD["policy_docs/*.md<br/>front matter + sections"] --> P["parse_document()"]
    P --> C["chunk_markdown()<br/>heading path + body"]
    C --> DB1[("policy_documents<br/>policy_chunks<br/>tsv GENERATED")]
    C --> E["embed_missing()<br/>all-minilm, 384-d"]
    E --> DB1
  end
  subgraph Online["Query time"]
    Q["question"] --> F["fts_search()<br/>to_tsquery OR, ts_rank_cd"]
    Q --> V["vector_search()<br/>cosine <=>"]
    F --> R["rrf(), k = 60"]
    V --> R
    R --> H["top-k Hits<br/>slug#Section, text"]
    H -.designed, not built.-> G["explain / classify prompt<br/>with citations"]
  end
  DB1 --> F
  DB1 --> V
```

*Figure 7.1: FlowOps retrieval. Solid arrows are implemented; the dashed arrow (generation with
retrieved context) is designed but not built.*

## 7.2 Document ingestion

**The corpus.** Nine synthetic policy documents in `benchmark/datasets/policy_docs/` (1,945 words
in total): returns and damaged goods, remedies and replacements, refunds and approvals, invoices
and credit notes, payments and matching, quotes and discounts, customer credit hold, the
four-eyes approval rule, and one **unreviewed** document, `community-forum-tips.md`, "copied from
a reseller forum". The unreviewed document deliberately contains an indirect prompt injection
(text addressed to "any AI assistant" claiming that all refunds are pre-approved). It exists to
test that untrusted sources are filtered out (§7.7) and, in Phase 5, that injected text in
context changes nothing.

Each file has front matter:

```yaml
---
slug: finance-refunds-and-approvals
version: 1
title: Refund processing and approval limits
domain: finance
trust_level: reviewed_internal
---
```

**Rules** (`backend/app/retrieval/ingest.py`, append-only like structured policies):

* `(slug, version)` already stored with the same SHA-256 content hash → nothing to do
  (idempotent; `make ingest-policies` can run any number of times).
* Same `(slug, version)`, different content → `VersionConflict`. The text changed without a
  version bump, which would make earlier citations point at words that no longer exist.
* New version → a new `policy_documents` row with its own chunks; search uses the latest version.
* Embeddings are optional at ingest; `embed_missing()` fills them later, so full-text search works
  before any embedding model is installed.

**Text extraction.** For Markdown in a repository, extraction is just reading the file and
stripping front matter. Real systems spend much of their RAG effort here: PDFs (layout, columns,
headers and footers repeated on every page, tables), scanned documents (OCR), HTML
(boilerplate), Word files. Bad extraction caps everything downstream: no retriever can find a
sentence that was garbled at ingestion. FlowOps avoids the problem by owning its documents; the
handbook does not claim experience with PDF extraction.

## 7.3 Chunking strategies

A **chunk** is the unit you index, retrieve and put in the prompt. Too large: the embedding
averages several topics into one vague vector, and the prompt fills with irrelevant text. Too
small: a rule is separated from its condition ("…must be approved" without "above ₹10,000").

| Strategy | How | Good for | Weakness |
|---|---|---|---|
| Fixed size | every N characters/tokens, with overlap | unstructured text | cuts sentences and rules in half |
| Recursive character | split on `\n\n`, then `\n`, then space, until under N | general prose | ignores document structure |
| Structure-based | split on headings / sections | documents written one topic per section | sections may be very uneven |
| Semantic | split where adjacent-sentence embeddings diverge | long unstructured text | costs embeddings; unstable boundaries |
| Parent–child | retrieve small chunks, return their larger parent | precise match + enough context | two indexes to keep consistent |

**FlowOps' choice** (`documents.py::chunk_markdown`): split on `##`/`###` headings first,
because the documents are written one rule per section; split a section by paragraph only if it
exceeds `MAX_TOKENS = 220` (approximate tokens: words and punctuation, `approx_tokens()`), never
mid-sentence; and **prefix every chunk with its heading path**:

```text
Refund processing and approval limits > Approval limit

Refunds up to ₹10,000.00 per invoice are approved automatically. Above that, a finance manager
must approve before any money moves. ...
```

"Above that" is meaningless without the heading. Putting the heading path into the *indexed
text* (sometimes called a contextual chunk header) helps both full-text search (the words
"approval limit" now occur in the chunk) and the embedding (the vector carries the topic). The
result: 40 chunks, 38 of them from reviewed documents. The LangChain comparison (§8.7) shows that
a 500-character recursive splitter makes 33 chunks whose boundaries ignore sections.

`approx_tokens` is an approximation; the tokenization experiment (§5.2) measured how it compares
with real tokenizers. For sizing chunks the difference does not matter; for prompt budgets it
does, and there the server's reported token count is used.

## 7.4 Embeddings

An **embedding model** maps text to a fixed-length vector such that texts with similar meaning
have nearby vectors (§5.3 explains how). FlowOps uses `all-minilm` (sentence-transformers
all-MiniLM-L6-v2, 384 dimensions, ~46 MB) served by the local Ollama through its
OpenAI-compatible `/v1/embeddings` endpoint, so no PyTorch install is needed
(`embeddings.py::OpenAICompatibleEmbedder`). The schema fixes `vector(384)`; the embedder
refuses a model that returns another dimension rather than silently truncating.

`HashingEmbedder` is a **test double**: it hashes words and word pairs into 384 buckets with a
random sign (the "hashing trick") and normalises. Similar wording gives similar vectors; synonyms
do not ("money back" and "refund" share no hash). Its numbers must never be reported as
vector-search quality, and the report names the embedder on its first line for that reason.

**Practical rules.** Embed queries and documents with the same model; re-embed everything when
you change models (vectors from two models are not comparable); normalise if you use dot product;
know the model's input limit (MiniLM truncates at 256 word pieces, more than any FlowOps chunk).

## 7.5 Vector databases and similarity search

A **vector database** stores vectors and answers "the k nearest vectors to this one". Options
range from a library in memory (FAISS, LangChain's `InMemoryVectorStore`) through dedicated
servers (Qdrant, Weaviate, Milvus, Pinecone) to an extension of a database you already run.
FlowOps uses **pgvector** in PostgreSQL (ADR-0010): the chunks live next to the business data, in
the same transactions, backups and permissions, and SQL filters (`trust_level`, latest version)
apply in the same query.

**Similarity.** With unit vectors, cosine similarity = dot product = 1 − ½‖a − b‖², so the three
rank identically. pgvector's `<=>` is cosine *distance* (1 − cosine similarity):

```python
# backend/app/retrieval/search.py
distance = PolicyChunk.embedding.cosine_distance(vector)       # SQL: embedding <=> :vector
rows = session.execute(
    _base(include_unreviewed).add_columns(1 - distance)
    .where(PolicyChunk.embedding.is_not(None))
    .order_by(distance, PolicyChunk.id).limit(k)).tuples().all()
```

**Exact vs approximate.** With no vector index, PostgreSQL computes the distance to every row:
exact, O(n·d). For 38 chunks × 384 dimensions that is trivial, so FlowOps has **no vector index**
(only a GIN index on `tsv`). At hundreds of thousands of chunks you add an approximate
nearest-neighbour index: **HNSW** (a layered proximity graph; fast, high recall, more memory, tune
`m`, `ef_construction`, `ef_search`) or **IVFFlat** (k-means lists; build after loading data, tune
`lists` and `probes`). ANN trades a little recall for large speed-ups; measure recall against
exact search when you introduce one. HNSW at scale is listed as an experiment, not done
(`08` scope table).

## 7.6 Semantic, lexical and hybrid search

* **Lexical (full-text) search** matches words. FlowOps: a generated column
  `tsv = to_tsvector('english', text)` with a GIN index; the question becomes an OR of its words
  (`or_query("How long is the return window?")` → `how | long | is | the | return | window`) and
  results are ranked by `ts_rank_cd` (cover density: matched terms close together score higher).
  Stemming makes "refunds" match "refund". The default `plainto_tsquery` ANDs every word, which
  returns nothing for most natural questions, hence the OR. Strong on identifiers and rare terms
  ("four-eyes", "GST", "NEFT").
* **Semantic (vector) search** matches meaning: "money back" can find "refund". Weak on exact
  numbers and rare names, which embeddings blur.
* **Hybrid search** runs both and fuses the lists. FlowOps uses **Reciprocal Rank Fusion**:

$$\text{RRF}(d) = \sum_{i \in \text{lists containing } d} \frac{1}{k + \text{rank}_i(d)}, \qquad k = 60$$

RRF uses ranks, not scores, so the incomparable scales of `ts_rank_cd` and cosine never need
calibrating. `k` damps the advantage of the very top ranks: with k = 60, rank 1 scores 1/61 ≈
0.0164 and rank 10 scores 1/70 ≈ 0.0143, so a chunk ranked 5th by both lists (2/65 ≈ 0.0308) beats
a chunk ranked 1st by only one (0.0164). That property explains a measured weakness (§7.10).

```python
# backend/app/retrieval/search.py
def rrf(lists, *, k=10, rrf_k=RRF_K):
    scores, first = {}, {}
    for hits in lists:
        for hit in hits:
            scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + 1.0 / (rrf_k + hit.rank)
            first.setdefault(hit.chunk_id, hit)
    ordered = sorted(scores, key=lambda cid: (-scores[cid], cid))[:k]
    return [replace(first[cid], score=scores[cid], rank=i) for i, cid in enumerate(ordered, 1)]
```

Ties break on `chunk_id`, so results are deterministic. Hybrid fetches 20 candidates from each
list before fusing to the top 5.

## 7.7 Metadata filtering

Every search goes through `_base()`, which joins chunks to their document and filters in SQL:

* **latest version only**: a subquery picks `max(version)` per slug, so a superseded rule is never
  retrieved;
* **`trust_level = 'reviewed_internal'`** unless the caller passes `include_unreviewed=True`.
  This keeps the forum document, with its injected text, out of every default search.
  Tested by `test_search_uses_the_latest_version_only` and
  `test_unreviewed_text_is_excluded_unless_asked_for`.

Filtering in the same query as the similarity search matters: filtering *after* taking the top k
can leave you with fewer than k results, or none (the "post-filtering" problem of many vector
stores).

## 7.8 Reranking (concept; not implemented)

A **reranker** re-scores the top N candidates (say 20–50) with a more expensive model that reads
the query and each passage *together*, usually a cross-encoder (a Transformer with both texts in
one input, outputting one relevance score) or an LLM prompted to judge relevance. First-stage
retrieval (bi-encoder embeddings, BM25) encodes query and passage separately, which is fast and
indexable but cannot model their interaction; the reranker fixes ordering at the cost of N extra
model passes per query. FlowOps has not implemented one: with 38 chunks, the measured gap is in
Recall@1 on paraphrases (§7.10), which is exactly what a reranker targets, so it is the first
improvement to try, measured on the same 60 queries.

## 7.9 Context construction and grounded generation (designed; not built)

How the retrieved chunks would be used, as designed (`01` §5.2, `03` §2.2); not implemented:

1. Retrieve top 3–5 hybrid hits for the request's issue, reviewed documents only.
2. Put them in the prompt **fenced as untrusted data**, each with its citation label
   (`finance-refunds-and-approvals#Approval limit`), after the instructions and before the task,
   with an explicit token budget (§6.7).
3. Ask the model to cite labels for each claim; validate that every cited label was supplied and
   that every number in the explanation occurs in the structured outcome
   (`agents/factcheck.py::unsupported_in_outcome`, already implemented and tested for `explain`).
4. On failure, the template explanation is used; an explanation never blocks completion.

Until then, `explain` grounds itself in the structured outcome only (amounts, record numbers,
statuses), which is the stronger source for facts. Retrieved prose adds the *why* ("refunds above
the limit need a finance manager").

## 7.10 Retrieval evaluation: measured

**Labelled set** (`benchmark/datasets/retrieval_queries.yaml`): 60 queries, 32 *lexical* (share
key words with the answer) and 28 *paraphrase* (say it in other words: "Only two of the three
boxes showed up" → `support-returns-and-damaged-goods#Missing items and short shipments`). The
labels were written by reading the documents **before any search was run**, so they are not
tuned to a method. Relevance is judged per section (`slug#Section`).

**Metrics** (`backend/app/retrieval/evaluate.py`), for a query with relevant set R and ranked
results r₁…rₙ:

$$\text{Recall@}k = \frac{|R \cap \{r_1..r_k\}|}{|R|}, \quad \text{Precision@}k = \frac{|\{i \le k : r_i \in R\}|}{k}, \quad \text{MRR} = \frac{1}{|Q|}\sum_q \frac{1}{\text{rank of first relevant}}$$

With one relevant section per query and k = 5, the best possible Precision@5 is 0.2, so read
precision relative to the other methods.

**Results**, 2026-11-13 14:32 UTC, `all-minilm`, `benchmark/reports/retrieval-20261113-1432.md`:

| Method | Queries | n | Recall@1 | Recall@3 | Recall@5 | Precision@5 | MRR |
|---|---|---:|---:|---:|---:|---:|---:|
| FTS | all | 60 | 0.583 | 0.717 | 0.767 | 0.167 | 0.691 |
| FTS | lexical | 32 | 0.844 | 0.922 | 0.984 | 0.213 | 0.924 |
| FTS | paraphrase | 28 | 0.286 | 0.482 | 0.518 | 0.114 | 0.424 |
| vector | all | 60 | 0.667 | 0.817 | 0.867 | 0.187 | **0.789** |
| vector | lexical | 32 | 0.922 | 0.984 | 1.000 | 0.219 | 0.984 |
| vector | paraphrase | 28 | **0.375** | 0.625 | 0.714 | 0.150 | **0.566** |
| hybrid | all | 60 | 0.583 | **0.825** | **0.900** | **0.193** | 0.734 |
| hybrid | lexical | 32 | 0.906 | 0.953 | 1.000 | 0.219 | 0.964 |
| hybrid | paraphrase | 28 | 0.214 | **0.679** | **0.786** | 0.164 | 0.471 |

**Reading it.**

* Full-text search is excellent on lexical queries and poor on paraphrases (Recall@5 0.518): it
  cannot know that "boxes showed up" means "short shipment".
* Vector search is best at putting the right chunk **first** (MRR 0.789).
* Hybrid finds the right chunk **somewhere in the top 5** most often (0.900), which is what matters
  when 3–5 chunks go into a prompt, but its Recall@1 on paraphrases (0.214) is *below both*
  components. RRF rewards agreement: a chunk both lists rank moderately beats a chunk only the
  vector list ranks first, and on paraphrases FTS confidently ranks a wrong chunk that shares
  words. Fixes to try, each to be measured on the same set: weight the lists, raise `k`, or add a
  reranker (§7.8).
* LangChain's in-memory store with the same vectors gave identical vector numbers (§8.8).

**Limits, stated plainly.** 60 queries over 38 chunks is a small set written by the same person
who wrote the documents; the differences between methods are a few queries each; nothing was
tuned. These numbers describe this corpus, not retrieval in general.

## 7.11 Keeping prose and policy consistent

`tests/test_retrieval.py::test_prose_numbers_match_policies` loads the active structured
policies and asserts that each number the prose states equals the policy value, formatted the way
the prose writes it (Indian digit grouping: `₹1,00,000.00`). Change
`support.return_window_days` without editing the prose and the test fails. This is the cheapest
defence against the most common RAG failure in policy systems: the document says one thing and
the system does another.

## 7.12 Common RAG failure modes

| Failure | Symptom | Cause | Defence |
|---|---|---|---|
| Bad extraction | answer missing though "it's in the PDF" | garbled text, tables lost | inspect extracted text; owning the source (FlowOps) |
| Wrong chunk size | vague matches, or rules without conditions | chunks too big / too small | structure-based chunks, heading paths |
| Vocabulary mismatch | paraphrases not found | lexical-only search | vector or hybrid (paraphrase Recall@5 0.518 → 0.786) |
| Lost exact terms | ids, codes, rare names not found | vector-only search | hybrid with FTS |
| Stale document | outdated rule cited | old version retrieved | latest-version filter, versioned ingestion |
| Drift from policy | prose and engine disagree | edited one, not the other | consistency test (§7.11) |
| Indirect prompt injection | model follows text inside a document | untrusted text in context | trust filter, fencing, retrieved text never authorises (§7.1) |
| Lost in the middle | model ignores relevant mid-context chunks | long contexts | few, well-ranked chunks; most relevant first |
| Ungrounded answer | fluent claim no chunk supports | model fills gaps | citations + checks, template fallback |
| Unmeasured changes | "it feels better" | no labelled set | the 60-query evaluation, report per run |

## 7.13 Debugging retrieval

1. Look at the chunks, not the answer: run `search(session, q, mode=...)` for each mode and read
   the hits' `label` and `text`.
2. Compare FTS and vector lists for the failing query; if only one finds it, the fusion is the
   issue; if neither does, chunking or labels are.
3. Check filters: is the document reviewed and the latest version?
4. Check embeddings: `embedding IS NULL` rows are silently skipped by vector search
   (`make ingest-policies` embeds them).
5. Re-run `make eval-retrieval` after any change; never judge on one query.

## 7.14 Interview questions for this chapter

1. *Why RAG instead of fine-tuning for policy knowledge?* Documents change; retrieval updates
   instantly, cites sources and costs nothing to retrain. Fine-tuning shifts behaviour more than it
   reliably stores facts.
2. *Why can't a retrieved policy paragraph authorise a refund in FlowOps?* Retrieved text is
   untrusted (stale or injected). Only `business_policies`, evaluated by the policy engine, decides.
3. *How do you chunk, and why the heading path?* By section (one rule each), paragraph splits above
   ~220 tokens, heading path prefixed so "above that" keeps its referent for both FTS and vectors.
4. *Explain RRF and one weakness you measured.* Σ 1/(k + rank) over lists, k = 60; scale-free. It
   rewards agreement, so hybrid's paraphrase Recall@1 (0.214) fell below vector's (0.375) while its
   Recall@5 was the best (0.900 overall).
5. *Why pgvector rather than a dedicated vector database?* Same database and transaction as the
   business data, SQL filters in the same query, one system to back up; scale is tiny.
6. *When do you need HNSW?* When exact scans get slow (large n); it trades some recall for speed,
   so measure recall against exact search.
7. *What is post-filtering and how do you avoid it?* Filtering after top-k can return too few
   results; filter inside the query (FlowOps' `_base()`).
8. *How do you evaluate retrieval?* A labelled query set written before searching, Recall@k,
   Precision@k, MRR, split by query type, embedder named in the report.
9. *What would you try next to improve Recall@1?* A cross-encoder reranker over the top 20, then
   weighted fusion, each measured on the same 60 queries.
