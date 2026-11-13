# 7. Retrieval-Augmented Generation (RAG)

> **Chapter status: not yet written.** The evidence for this chapter comes from **Phase 4**,
> which has not started. Following the handbook's rule, nothing here is invented ahead of
> the implementation. This page records what exists today and what the chapter will contain.

## What exists today

The storage is in place: `policy_documents` (slug, version, trust level, content hash) and
`policy_chunks` (heading path, text, a generated `tsvector` column with a GIN index, a
`vector(384)` embedding column, token count) are **Implemented · Tested** at the constraint level.
There is no ingestion, chunking, embedding or search code yet. By design (ADR-0010), retrieval in
FlowOps is **advisory only**: structured policies in `business_policies` are the sole authority,
and retrieved prose may ground explanations and classification but can never grant a permission.

## What this chapter will cover

- What RAG is and why it is needed; why FlowOps uses it only for grounding and explanation
- Document ingestion, text extraction, chunking strategies (heading-aware), token counts
- Embedding models (384-dimension local model planned) and vector similarity
- Vector databases vs pgvector in PostgreSQL; exact search vs ANN indexes (HNSW, IVFFlat)
- Semantic, full-text and hybrid search with reciprocal-rank fusion (RRF)
- Metadata filtering (domain, trust level), reranking, context construction, grounded generation and citation
- Retrieval evaluation: Recall@k, Precision@k, MRR on a labelled query set, compared across full-text, vector and hybrid (measured numbers only)
- Failure modes, including poisoned documents (indirect prompt injection) and drift between prose and structured policy

Each concept will follow the teaching sequence of the specification: definition → why it
exists → internal mechanism → data flow → mathematics where useful → example → how FlowOps
uses it → common mistakes → failure scenarios and debugging → trade-offs → interview
questions.
