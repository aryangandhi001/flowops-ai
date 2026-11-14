# LangChain primitives: offline results

_Generated 2026-11-13 18:31 UTC by `experiments/langchain/primitives.py` with langchain-core 1.7.3. Fake chat model; every statement below is asserted by the script._

## 1. Prompt templates

`ChatPromptTemplate.from_messages([("system", ...), ("human", "{request}")])` turns a dict into a list of typed messages (`ChatPromptValue`).
- input variables: `['request']`; message types: `['system', 'human']`
- user text containing `{system}` is substituted verbatim, not re-templated (checked).
- FlowOps equivalent: `prompts/understand.md` + `Prompt.render()` (`str.format`) and `fence_untrusted()`; same idea, plus a version string recorded on every `llm_calls` row.

## 2. Runnables and LCEL composition

`prompt | model | parser` builds a `RunnableSequence`; each step's output is the next step's input. Every Runnable has `invoke`, `batch`, `stream` and async twins.
- `type(chain)` = `RunnableSequence`; `invoke` returned `Understanding(intent='support.refund_request', invoice_numbers=['INV-1001'])`
- `batch([...])` returned 2 results.
- FlowOps equivalent: plain function calls in `app/agents/tasks.py` (`understand()` = render → `call_structured()` → check → fallback). Easier to step through in a debugger; no streaming needed for JSON extraction.

## 3. Output parsers, retry, repair, fallbacks

`PydanticOutputParser(Understanding)` rejects a reply with an invented `"approved": true` field (our schema has `extra="forbid"`):
  `Failed to parse Understanding from completion {"intent": "support.refund_request", "invoice_numbers": ["INV-10…`
- `.with_retry(...)` re-runs the same input; it cannot tell the model what was wrong. At temperature 0 that usually reproduces the error.
- A *repair* (error list fed back, one extra call) had to be written by hand with `RunnableLambda`: the second call carried 4 messages instead of 2 (checked).
- `.with_fallbacks([rule_based])` returned the deterministic answer when the model's output was not JSON.
- FlowOps equivalent: `app/llm/structured.py` does all three in one policy: transient errors → bounded retry with jittered backoff; invalid output → exactly one repair with the errors; then a typed failure that the task turns into the Config A fallback. Each attempt is an `llm_calls` row.

## 4. Valid is not the same as true

A reply naming `ORD-4242`, which is not in the request, is schema-valid, so the parser accepts it.
- FlowOps' `check_understanding()` rejects it: `ORD-4242 does not appear in the request`. In `call_structured()` that triggers the repair, then the fallback.
- Lesson: parsers check shape. Facts need a check against the source, written by you.

## 5. Tools

`@tool` turns a typed function into name + description + JSON Schema + callable. `convert_to_openai_tool` shows what a model would be sent.
- from type hints only: `invoice_number` → `{"type": "string"}`
- reusing FlowOps' own `RequestRefundArgs` as `args_schema`: `invoice_number` → `{"pattern": "^INV-\\d{4,9}$", "type": "string"}`
- `tool.invoke(args)` calls the function directly: nothing between the model's tool call and the side effect.
- FlowOps equivalent: `ToolSpec` in `app/tools/registry.py` carries the same schema **plus** `permission`, `policy`, `approval_action`, `critical`, `postconditions`; every call goes through `ToolExecutor` (RBAC → policy → approval → idempotency → audit). A LangChain tool has none of those by default.

## 6. Text splitters

Same 9 policy files (front matter removed for the header splitter):
- FlowOps `chunk_markdown` (`##` sections, split above ~220 word-tokens, heading path prefixed): **40** chunks
- `MarkdownHeaderTextSplitter` on `#`/`##`: **40** chunks (40 with a `section` in metadata); no size limit, so a long section stays one chunk
- `RecursiveCharacterTextSplitter(500, overlap 50)`: **33** chunks; boundaries ignore sections, so a chunk can no longer be labelled `slug#Section` for the relevance judgements.
- Header splitting puts the heading into metadata, not into the text; FlowOps puts the heading path into the indexed text on purpose (it helps both FTS and embeddings).

## 7. Embeddings, vector stores, retrievers

`InMemoryVectorStore` with 38 reviewed chunks; `.as_retriever(k=3)` is a Runnable returning `Document`s. `RunnableParallel` ran it beside another step.
- Offline, the store uses FlowOps' `HashingEmbedder` (hashed words and word pairs, the test double) through a 10-line `Embeddings` adapter: LangChain needs only `embed_documents` and `embed_query`.
- top hit for "return window for damaged items": `support-returns-and-damaged-goods#Wrong item delivered`
- `live_compare.py` repeats this with real embeddings (all-minilm) and scores it on the 60 labelled queries.
- FlowOps equivalent: `app/retrieval/search.py`: pgvector cosine + PostgreSQL FTS + RRF, filtered to reviewed documents and the latest version, in the same database as the business data.
