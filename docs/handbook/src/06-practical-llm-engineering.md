# 6. Practical LLM Engineering

> **Chapter status: not yet written.** The evidence for this chapter comes from **Phase 4**,
> which has not started. Following the handbook's rule, nothing here is invented ahead of
> the implementation. This page records what exists today and what the chapter will contain.

## What exists today

Nothing is implemented yet. The design is in `01` §5 and ADR-0004: an own provider-independent
client (`backend/app/llm/`) with OpenAI-compatible, Anthropic, scripted-replay and fault-injecting
adapters; structured output validated by Pydantic with one repair attempt; usage → cost
accounting from a configured price table; per-run budgets of 6 LLM calls, a 30 s timeout per call
and 2 retries with exponential backoff and jitter (`05` §6). Agent tasks (`understand`,
`disambiguate`, `select_option`, `explain` + fact check) have versioned prompts and closed output
schemas.

## What this chapter will cover

- Prompt engineering, system and user prompts, instruction hierarchy, few-shot examples (dev scenarios only, for leakage control)
- Structured outputs: JSON mode vs schema-constrained decoding vs validated output, and why FlowOps validates regardless
- JSON Schema and Pydantic validation; the repair loop; deterministic fallback; escalation with `llm_output_invalid`
- Function/tool calling and why Config C does not let the model call tools freely
- Context engineering: delimited untrusted sections, redacted fact sheets, candidate lists
- Token management, token counting and cost estimation; latency measurement
- Model selection and provider abstraction; open-weight vs API models
- Retries, timeouts, fallbacks and handling malformed responses
- The actual LLM request/response lifecycle in FlowOps, traced through `llm_calls` rows

Each concept will follow the teaching sequence of the specification: definition → why it
exists → internal mechanism → data flow → mathematics where useful → example → how FlowOps
uses it → common mistakes → failure scenarios and debugging → trade-offs → interview
questions.
