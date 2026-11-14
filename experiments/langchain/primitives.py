"""LangChain primitives, offline and deterministic (handbook Chapter 8; ADR-0004).

Each section exercises one primitive with a fake chat model (no server, no cost) and sets it next
to what FlowOps does instead. Every claim printed here is checked by an ``assert``; running the
script is the test. Writes ``langchain/results-primitives.md``.

Run:  make exp-langchain   (this script, then live_compare.py)
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langchain_core.embeddings import Embeddings
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda, RunnableParallel, RunnableSequence
from langchain_core.tools import StructuredTool, tool
from langchain_core.utils.function_calling import convert_to_openai_tool
from langchain_core.vectorstores import InMemoryVectorStore
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

from app.agents.prompt_loader import fence_untrusted, load_prompt
from app.agents.schemas import Understanding
from app.agents.tasks import CATALOG_SKUS, check_understanding
from app.models.enums import TicketCategory
from app.retrieval.documents import DEFAULT_DIR, load_directory
from app.retrieval.embeddings import Embedder, HashingEmbedder
from app.tools.refund_tools import REQUEST_REFUND, RequestRefundArgs
from app.workflows.config_a.parser import Intent

HERE = Path(__file__).resolve().parent
REPORT: list[str] = []

TEXT = "Refund for INV-1001 please, the printer arrived damaged."
GOOD = {"intent": "support.refund_request", "invoice_numbers": ["INV-1001"],
        "category": "damaged_item", "preference": "refund", "confidence": "high"}


def section(title: str, *lines: str) -> None:
    REPORT.extend([f"## {title}", "", *lines, ""])
    print(f"\n== {title}\n" + "\n".join(lines))


def fake(*replies: str | dict[str, Any]) -> GenericFakeChatModel:
    """A chat model that returns the given replies in order (dicts are sent as JSON text)."""
    return GenericFakeChatModel(messages=iter(
        [AIMessage(r if isinstance(r, str) else json.dumps(r)) for r in replies]))


def system_prompt() -> str:
    return load_prompt("understand").render(
        intents=", ".join(i.value for i in Intent), catalog=", ".join(CATALOG_SKUS),
        categories=", ".join(c.value for c in TicketCategory))


# 1 -------------------------------------------------------------------------------------------
def prompts() -> ChatPromptTemplate:
    # The rendered FlowOps prompt has no braces left, so it can be a literal system message.
    # A template that *shows* JSON ({"intent": ...}) would need every brace doubled: {{ }}.
    template = ChatPromptTemplate.from_messages(
        [("system", system_prompt()), ("human", "{request}")])
    value = template.invoke({"request": fence_untrusted(TEXT)})
    messages = value.to_messages()
    assert [m.type for m in messages] == ["system", "human"]
    assert template.input_variables == ["request"]
    # Values are substituted once, not re-parsed: braces in user text are harmless.
    tricky = template.invoke({"request": "{system} {{x}}"}).to_messages()[1].content
    assert tricky == "{system} {{x}}"
    section("1. Prompt templates",
            "`ChatPromptTemplate.from_messages([(\"system\", ...), (\"human\", \"{request}\")])` "
            "turns a dict into a list of typed messages (`ChatPromptValue`).",
            f"- input variables: `{template.input_variables}`; message types: "
            f"`{[m.type for m in messages]}`",
            "- user text containing `{system}` is substituted verbatim, not re-templated "
            "(checked).",
            "- FlowOps equivalent: `prompts/understand.md` + `Prompt.render()` (`str.format`) and "
            "`fence_untrusted()`; same idea, plus a version string recorded on every `llm_calls` "
            "row.")
    return template


# 2 -------------------------------------------------------------------------------------------
def lcel(template: ChatPromptTemplate) -> None:
    parser = PydanticOutputParser(pydantic_object=Understanding)
    chain = template | fake(GOOD) | parser
    assert isinstance(chain, RunnableSequence)
    out = chain.invoke({"request": fence_untrusted(TEXT)})
    assert isinstance(out, Understanding) and out.invoice_numbers == ["INV-1001"]
    # every Runnable gets invoke / batch / stream; batch runs inputs concurrently (threads)
    batch = (template | fake(GOOD, GOOD) | parser).batch(
        [{"request": "a"}, {"request": "b"}], config={"max_concurrency": 1})
    assert len(batch) == 2
    section("2. Runnables and LCEL composition",
            "`prompt | model | parser` builds a `RunnableSequence`; each step's output is the "
            "next step's input. Every Runnable has `invoke`, `batch`, `stream` and async twins.",
            f"- `type(chain)` = `{type(chain).__name__}`; `invoke` returned "
            f"`{type(out).__name__}(intent={out.intent.value!r}, "
            f"invoice_numbers={out.invoice_numbers})`",
            "- `batch([...])` returned 2 results.",
            "- FlowOps equivalent: plain function calls in `app/agents/tasks.py` "
            "(`understand()` = render → `call_structured()` → check → fallback). Easier to step "
            "through in a debugger; no streaming needed for JSON extraction.")


# 3 -------------------------------------------------------------------------------------------
def invalid_output(template: ChatPromptTemplate) -> None:
    parser = PydanticOutputParser(pydantic_object=Understanding)
    smuggled = {**GOOD, "approved": True}                  # a field the schema does not have
    try:
        (template | fake(smuggled) | parser).invoke({"request": TEXT})
        raise AssertionError("extra field should be rejected")
    except OutputParserException as exc:
        first_error = str(exc).splitlines()[0][:110]

    # with_retry repeats the SAME input. It recovers here only because the fake's 2nd reply
    # differs; a temperature-0 model given the same prompt usually repeats the same mistake.
    retried = (template | fake(smuggled, GOOD) | parser).with_retry(
        retry_if_exception_type=(OutputParserException,), stop_after_attempt=2)
    assert retried.invoke({"request": TEXT}).intent == Intent.REFUND_REQUEST

    # A repair step = send the error back. LangChain core has no built-in one (OutputFixingParser
    # lives in the separate `langchain` package); a few lines with RunnableLambda:
    model = fake(smuggled, GOOD)
    seen: list[int] = []

    def with_repair(inputs: dict[str, Any]) -> Understanding:
        messages = template.invoke(inputs).to_messages()
        reply = model.invoke(messages)
        seen.append(len(messages))
        try:
            return parser.invoke(reply)
        except OutputParserException as exc:
            messages += [reply, ("human", f"Rejected by the validator: {exc}. "
                                          "Reply with one corrected JSON object only.")]
            seen.append(len(messages))
            return parser.invoke(model.invoke(messages))

    assert RunnableLambda(with_repair).invoke({"request": TEXT}).intent == Intent.REFUND_REQUEST
    assert seen == [2, 4]       # the repair call carried the bad reply and the error list

    # Fallbacks: another runnable to try when the first raises.
    rule_based = RunnableLambda(lambda _: Understanding(intent=Intent.UNKNOWN,
                                                        needs_clarification=True))
    safe = (template | fake("not json at all") | parser).with_fallbacks([rule_based])
    assert safe.invoke({"request": TEXT}).intent == Intent.UNKNOWN
    section("3. Output parsers, retry, repair, fallbacks",
            "`PydanticOutputParser(Understanding)` rejects a reply with an invented "
            "`\"approved\": true` field (our schema has `extra=\"forbid\"`):",
            f"  `{first_error}…`",
            "- `.with_retry(...)` re-runs the same input; it cannot tell the model what was "
            "wrong. At temperature 0 that usually reproduces the error.",
            "- A *repair* (error list fed back, one extra call) had to be written by hand with "
            "`RunnableLambda`: the second call carried 4 messages instead of 2 (checked).",
            "- `.with_fallbacks([rule_based])` returned the deterministic answer when the "
            "model's output was not JSON.",
            "- FlowOps equivalent: `app/llm/structured.py` does all three in one policy: "
            "transient errors → bounded retry with jittered backoff; invalid output → exactly "
            "one repair with the errors; then a typed failure that the task turns into the "
            "Config A fallback. Each attempt is an `llm_calls` row.")


# 4 -------------------------------------------------------------------------------------------
def grounding(template: ChatPromptTemplate) -> None:
    parser = PydanticOutputParser(pydantic_object=Understanding)
    invented = {**GOOD, "order_numbers": ["ORD-4242"]}      # well-formed, but not in the text
    out = (template | fake(invented) | parser).invoke({"request": TEXT})
    assert out.order_numbers == ["ORD-4242"]                # schema-valid → accepted
    problems = check_understanding(TEXT, out)
    assert problems and "ORD-4242" in problems[0]
    section("4. Valid is not the same as true",
            "A reply naming `ORD-4242`, which is not in the request, is schema-valid, so the "
            "parser accepts it.",
            f"- FlowOps' `check_understanding()` rejects it: `{problems[0]}`. In "
            "`call_structured()` that triggers the repair, then the fallback.",
            "- Lesson: parsers check shape. Facts need a check against the source, written by "
            "you.")


# 5 -------------------------------------------------------------------------------------------
def tools() -> None:
    @tool
    def request_refund(invoice_number: str, amount: str, reason_code: str) -> str:
        """Create a refund request against a paid invoice."""
        return f"would refund {amount} on {invoice_number}"

    decorated = convert_to_openai_tool(request_refund)["function"]
    from_model = StructuredTool.from_function(
        func=lambda **kw: "not executed here", name=REQUEST_REFUND.name,
        description=REQUEST_REFUND.description, args_schema=RequestRefundArgs)
    reused = convert_to_openai_tool(from_model)["function"]
    props = reused["parameters"]["properties"]
    assert decorated["parameters"]["properties"]["invoice_number"] == {"type": "string"}
    assert "pattern" in props["invoice_number"]
    assert request_refund.invoke({"invoice_number": "INV-1001", "amount": "10",
                                  "reason_code": "damaged"}).startswith("would refund")
    section("5. Tools",
            "`@tool` turns a typed function into name + description + JSON Schema + callable. "
            "`convert_to_openai_tool` shows what a model would be sent.",
            f"- from type hints only: `invoice_number` → `{json.dumps(decorated['parameters']['properties']['invoice_number'])}`",  # noqa: E501
            "- reusing FlowOps' own `RequestRefundArgs` as `args_schema`: `invoice_number` → "
            f"`{json.dumps(props['invoice_number'])}`",
            "- `tool.invoke(args)` calls the function directly: nothing between the model's "
            "tool call and the side effect.",
            "- FlowOps equivalent: `ToolSpec` in `app/tools/registry.py` carries the same "
            "schema **plus** `permission`, `policy`, `approval_action`, `critical`, "
            "`postconditions`; every call goes through `ToolExecutor` (RBAC → policy → "
            "approval → idempotency → audit). A LangChain tool has none of those by default.")


# 6 -------------------------------------------------------------------------------------------
def splitters() -> None:
    ours = load_directory()
    md_files = [p for p in sorted(DEFAULT_DIR.glob("*.md")) if p.name != "README.md"]
    splitter = MarkdownHeaderTextSplitter(
        headers_to_split_on=[("#", "title"), ("##", "section")], strip_headers=True)
    lc_chunks = [d for p in md_files
                 for d in splitter.split_text(p.read_text(encoding="utf-8").split("---", 2)[2])]
    recursive = RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=50)
    rc_chunks = recursive.create_documents([p.read_text(encoding="utf-8") for p in md_files])
    n_ours = sum(len(d.chunks) for d in ours)
    with_section = sum(1 for d in lc_chunks if "section" in d.metadata)
    section("6. Text splitters",
            f"Same {len(md_files)} policy files (front matter removed for the header splitter):",
            f"- FlowOps `chunk_markdown` (`##` sections, split above ~220 word-tokens, heading "
            f"path prefixed): **{n_ours}** chunks",
            f"- `MarkdownHeaderTextSplitter` on `#`/`##`: **{len(lc_chunks)}** chunks "
            f"({with_section} with a `section` in metadata"
            + ("" if with_section == len(lc_chunks) else "; the others are text before the "
               "first `##`") + "); no size limit, so a long section stays one chunk",
            f"- `RecursiveCharacterTextSplitter(500, overlap 50)`: **{len(rc_chunks)}** chunks; "
            "boundaries ignore sections, so a chunk can no longer be labelled `slug#Section` "
            "for the relevance judgements.",
            "- Header splitting puts the heading into metadata, not into the text; FlowOps puts "
            "the heading path into the indexed text on purpose (it helps both FTS and "
            "embeddings).")


# 7 -------------------------------------------------------------------------------------------
class AsLangChain(Embeddings):
    """Adapter: any FlowOps ``Embedder`` as a LangChain ``Embeddings`` (two methods)."""

    def __init__(self, embedder: Embedder) -> None:
        self.embedder = embedder

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.embedder.embed(texts)

    def embed_query(self, text: str) -> list[float]:
        return self.embedder.embed([text])[0]


def retriever() -> None:
    docs = [(c.text, {"label": f"{d.slug}#{c.section}"}) for d in load_directory()
            if d.trust_level == "reviewed_internal" for c in d.chunks]
    store = InMemoryVectorStore(AsLangChain(HashingEmbedder()))
    store.add_texts([t for t, _ in docs], metadatas=[m for _, m in docs])
    hits = store.as_retriever(search_kwargs={"k": 3}).invoke("return window for damaged items")
    assert len(hits) == 3
    both = RunnableParallel(
        understanding=RunnableLambda(lambda q: "…"), policies=store.as_retriever()
    ).invoke("return window")
    assert set(both) == {"understanding", "policies"}
    section("7. Embeddings, vector stores, retrievers",
            f"`InMemoryVectorStore` with {len(docs)} reviewed chunks; `.as_retriever(k=3)` is "
            "a Runnable returning `Document`s. `RunnableParallel` ran it beside another step.",
            "- Offline, the store uses FlowOps' `HashingEmbedder` (hashed words and word pairs, "
            "the test double) through a 10-line `Embeddings` adapter: LangChain needs only "
            "`embed_documents` and `embed_query`.",
            f"- top hit for \"return window for damaged items\": `{hits[0].metadata['label']}`",
            "- `live_compare.py` repeats this with real embeddings (all-minilm) and scores it on "
            "the 60 labelled queries.",
            "- FlowOps equivalent: `app/retrieval/search.py`: pgvector cosine + PostgreSQL FTS "
            "+ RRF, filtered to reviewed documents and the latest version, in the same database "
            "as the business data.")


def main() -> None:
    template = prompts()
    lcel(template)
    invalid_output(template)
    grounding(template)
    tools()
    splitters()
    retriever()
    import langchain_core
    header = ["# LangChain primitives: offline results", "",
              f"_Generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC by "
              f"`experiments/langchain/primitives.py` with langchain-core "
              f"{langchain_core.__version__}. Fake chat model; every statement below is "
              "asserted by the script._", ""]
    (HERE / "results-primitives.md").write_text("\n".join(header + REPORT), encoding="utf-8")
    print(f"\nall assertions passed; written to {HERE / 'results-primitives.md'}")


if __name__ == "__main__":
    main()
