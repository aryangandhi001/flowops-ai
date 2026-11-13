# 5. LLM Fundamentals

> **Chapter status: not yet written.** The evidence for this chapter comes from **Phase 4 (LLM integration)**,
> which has not started. Following the handbook's rule, nothing here is invented ahead of
> the implementation. This page records what exists today and what the chapter will contain.

## What exists today

No LLM is integrated yet. The configuration fields `llm_provider` (default `"none"`), `llm_model`,
`llm_base_url`, `llm_api_key`, `llm_timeout_seconds` and `llm_max_retries` exist in
`backend/app/core/config.py` but nothing reads them. The `llm_calls` table (tokens, latency, cost,
status, prompt version, request hash; raw prompts deliberately not stored) is **Implemented ·
Tested** at the constraint level. The LLM plan (decision D3) is recorded in `07` E3 and ADR-0004:
open-weight models by default, a small quantized model locally through Ollama on a 4 GB GPU, a
stronger open model for benchmark runs on a cloud GPU notebook, and a paid API optional and only
for comparison.

## What this chapter will cover

- What LLMs are; tokenization (BPE, WordPiece, SentencePiece), tokens and vocabulary, with a measured experiment on FlowOps requests (₹ amounts, invoice numbers, Hindi-English mixing)
- Embeddings and vector representations; cosine similarity
- The Transformer: encoder and decoder architectures, self-attention, Q/K/V projections, scaled dot-product attention softmax(QKᵀ/√d_k)V and why √d_k, causal masking, multi-head attention, positional encodings (sinusoidal, learned, RoPE), feed-forward blocks, residual connections, layer normalization (pre-LN vs post-LN), with tensor shapes at each step and a NumPy toy over a 5-token example
- Autoregressive generation and the cross-entropy objective; pretraining and instruction tuning; alignment at the level needed to reason about behaviour
- Inference: context windows, KV cache, greedy decoding, temperature, top-k and top-p sampling, and why determinism cannot be assumed
- Hallucinations: causes and mitigations
- A step-by-step walk of one FlowOps request: text → tokens → embeddings → layers → logits → sampled tokens → validated JSON
- A clear split between what FlowOps implements (calling a model, validating its output) and what is studied for broader LLM engineering knowledge

Each concept will follow the teaching sequence of the specification: definition → why it
exists → internal mechanism → data flow → mathematics where useful → example → how FlowOps
uses it → common mistakes → failure scenarios and debugging → trade-offs → interview
questions.
