# ADR-0004 — Own provider-independent LLM client; LangChain only in experiments

- **Status:** Accepted · **Date:** 2026-11-12

## Context
The specification requires a provider-independent adapter with structured outputs and tool
calling. We need precise control over timeouts, retries, structured-output validation,
token/cost capture and fault injection, and deterministic replay in tests.

## Options
1. LangChain chat-model abstractions (`init_chat_model`, `with_structured_output`, `bind_tools`).
2. **A small `LLMClient` protocol of our own** with adapters: Anthropic (official SDK),
   OpenAI-compatible (covers OpenAI, Gemini's compatible endpoint, local servers such as
   Ollama/vLLM), Scripted (replay), FaultInjecting (wrapper).
3. Call one vendor SDK directly from application code.

## Decision
Option 2. LangChain primitives are taught and exercised in `experiments/langchain/`, with a
written comparison. `langchain-core` is still present as a transitive dependency of LangGraph,
but the application does not depend on its chat-model layer.

## Consequences
- ➕ Every behaviour that matters for reliability (retry policy, repair loop, usage accounting,
  fault injection) is in ~300 lines we can read and test.
- ➕ The Scripted adapter makes all orchestration tests deterministic and free.
- ➖ We maintain adapters ourselves and must track provider API changes. Each adapter uses the
  provider's official SDK, not hand-rolled HTTP, to limit this.
- ➖ We give up LangChain's breadth of integrations, which this project does not need.

## Revisit when
We need many providers or LangChain-ecosystem features (tracing integrations, many retrievers)
that would cost more to reimplement than to adopt.

## Note (2026-11-12, does not change this decision)
The owner chose open-weight models over a paid API by default (decision D3 in
`docs/PROGRESS.md`). This raises the value of this ADR: the OpenAI-compatible adapter serves
Ollama locally and vLLM/llama.cpp servers on Kaggle without new code, and the Anthropic adapter
remains available for an optional comparison run.
