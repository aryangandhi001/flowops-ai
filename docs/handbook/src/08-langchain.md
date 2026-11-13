# 8. LangChain

> **Chapter status: not yet written.** The evidence for this chapter comes from **Phase 4 (isolated experiments)**,
> which has not started. Following the handbook's rule, nothing here is invented ahead of
> the implementation. This page records what exists today and what the chapter will contain.

## What exists today

LangChain is **not** an application dependency, by decision (ADR-0004): the application calls
models through its own small client so that timeouts, validation, cost accounting and fault
injection are explicit and testable. LangChain will be studied in isolated experiments under
`experiments/`, version-pinned, that the application does not import. Nothing exists yet.

## What this chapter will cover

- Chat models, prompt templates, output parsers and structured output
- Tools and tool binding; retrievers, document loaders, text splitters, embeddings
- Runnables and composition (LCEL); integrations
- Current recommended APIs (checked against the installed version, not memory)
- When LangChain helps and when a direct provider SDK is simpler; why FlowOps chose its own client
- How LangChain relates to LangGraph

Each concept will follow the teaching sequence of the specification: definition → why it
exists → internal mechanism → data flow → mathematics where useful → example → how FlowOps
uses it → common mistakes → failure scenarios and debugging → trade-offs → interview
questions.
