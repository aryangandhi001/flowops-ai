# 5. LLM Fundamentals

> **Chapter status.** Written for Phase 4. This chapter is mostly **concepts studied for broader
> LLM engineering knowledge**: FlowOps calls models; it does not train or implement one. Where
> FlowOps touches a concept, the section says so. The three experiments cited are **Implemented ·
> Tested** (each claim asserted or measured by the script): `experiments/tokenization/`
> (`make exp-tokens`), `experiments/transformer/attention_toy.py` (`make exp-transformer`), and
> the live traces of Chapter 6. Architecture numbers for the development model come from the
> running server (`/api/show` on `qwen2.5:3b`, read 2026-11-14).

| Concept | In FlowOps |
|---|---|
| Tokens, context windows, sampling parameters | **Used**: token counts on every `llm_calls` row; `temperature = 0`; output budgets per task |
| Embeddings, cosine similarity | **Used**: `all-minilm` 384-d vectors in pgvector (Chapter 7) |
| Tokenization (BPE) | **Studied**: a byte-level BPE written from scratch + four real tokenizers measured |
| Attention, Transformer blocks | **Studied**: one causal head in NumPy with shapes; Qwen2.5-3B's real dimensions |
| Pretraining, instruction tuning, alignment | **Studied only** (fine-tuning is a post-MVP `STRETCH`, D3) |
| Hallucination | **Defended against**: grounding checks, closed schemas, fallbacks (Chapter 6) |

## 5.1 What an LLM is

**Definition.** A large language model is a neural network trained to predict the next token of
text given the previous tokens. Formally it computes a probability distribution
P(x_t | x_1, …, x_{t−1}) over a fixed vocabulary, and generates text by repeatedly sampling a
token from that distribution and appending it to the input (§5.10). "Large" refers to the
parameter count (billions) and training data (trillions of tokens).

**Why it can do useful work.** Predicting the next token well across a vast corpus forces the
network to model grammar, facts, formats and some reasoning patterns. Instruction tuning (§5.10)
then shapes that predictor into something that follows requests. Nothing in the objective rewards
*truth*, only *likelihood*: the root of hallucination (§5.13).

**The model FlowOps uses in development**, as the server reports it:

| Property | Qwen2.5-3B-Instruct (`qwen2.5:3b` in Ollama) |
|---|---|
| Architecture | decoder-only Transformer (`qwen2`) |
| Parameters | 3,085,938,688 |
| Layers (blocks) | 36 |
| Model width d_model | 2048 |
| Attention heads | 16 query heads, **2** key/value heads (grouped-query attention, §5.6) |
| Head width | 2048 / 16 = 128 |
| Feed-forward width | 11,008 (SwiGLU, §5.8) |
| Normalisation | RMSNorm, ε = 10⁻⁶ |
| Positions | RoPE, base 1,000,000 (§5.7) |
| Context length | 32,768 tokens |
| Vocabulary | byte-level BPE, 151,643 tokens + 22 special tokens (151,936 embedding rows, padded) |
| Weights file | GGUF, `Q4_K_M` quantization (~4.5 bits per weight), 1.9 GB |
| Licence | Qwen Research licence (not Apache 2.0, unlike some larger Qwen2.5 sizes): fine for this learning project, to be checked before any commercial use |

The parameter count can be reproduced from the shapes, which is a good check that you understand
the architecture: per block, attention = W_Q (2048×2048) + W_K, W_V (2048×256 each, 2 KV heads ×
128) + W_O (2048×2048) = 9,437,184; feed-forward = 3 × 2048 × 11,008 = 67,633,152; × 36 blocks =
2,774,532,096; plus the embedding table 151,936 × 2048 = 311,164,928 (shared with the output
layer). Total 3,085,697,024. The remaining 241,664 are the Q/K/V biases (36 × 2,560) and RMSNorm
weights (36 × 2 × 2048 + 2048): exactly the server's figure.

## 5.2 Tokenization

**Definition.** A tokenizer maps text to a sequence of integer ids from a fixed vocabulary and
back. Models never see characters; they see token ids. Everything you pay for, every context
limit and every output budget is in tokens.

**Why not characters or words?** Characters make sequences long (attention cost grows with length
squared, §5.5) and each step carries little meaning. Whole words make the vocabulary unbounded and
leave no way to represent a new word, a typo or "INV-1004". **Subword** tokenization is the
compromise: frequent strings become one token, rare strings are spelled from smaller pieces.

**Algorithms.**

* **BPE (byte-pair encoding)**: start from single symbols; repeatedly merge the most frequent
  adjacent pair into a new token; record the merges. GPT-2, GPT-4's `cl100k_base`, GPT-4o's
  `o200k_base`, Llama 3 and Qwen2.5 use **byte-level** BPE: the base symbols are the 256 byte
  values, so any string can be encoded and there is never an "unknown" token.
* **WordPiece** (BERT): like BPE but merges the pair that most increases training-data likelihood;
  marks word continuations with `##`.
* **SentencePiece / Unigram** (T5, many multilingual models): treats text as a raw stream with
  spaces as a symbol (`▁`), and Unigram starts from a large vocabulary and prunes pieces that least
  reduce likelihood.

**The mechanism, from scratch** (`experiments/tokenization/bpe_toy.py`, 117 lines): pre-tokenize
with GPT-2's regex so merges never cross word boundaries; start each word as its UTF-8 bytes; count
adjacent pairs weighted by word frequency; merge the most frequent; repeat. Encoding applies merges
in the order learned.

```python
# experiments/tokenization/bpe_toy.py (core of training)
for _ in range(num_merges):
    pairs = Counter()
    for word, freq in corpus.items():
        for pair in itertools.pairwise(word):
            pairs[pair] += freq
    best, count = pairs.most_common(1)[0]
    new_id = 256 + len(self.merges)
    self.merges[best] = new_id
    self.vocab[new_id] = self.vocab[best[0]] + self.vocab[best[1]]
    corpus = Counter({_merge(w, best, new_id): f for w, f in corpus.items()})
```

Trained with 500 merges on the 9 policy documents, it encodes `Refund ₹14,160 for INV-1004
please` in 22 tokens: `R · e · fund · ␣₹ · 1 · 4 · , · 1 · 6 · 0 · ␣for · ␣I · N · V · - · 1 · 00 · 4 ·
␣p · le · as · e`. It learned "fund", " for" and "00" from the policies; "please" never occurs there,
so it is spelled in pieces. Real tokenizers do the same with ~100k–200k merges learned from
terabytes.

**Measured on FlowOps requests** (`experiments/tokenization/results.md`; `ollama` = what the
server reports for the text sent as one chat message, so it includes the chat template):

| Sample | chars | UTF-8 bytes | toy BPE | cl100k_base | o200k_base | Qwen2.5 | Ollama |
|---|---:|---:|---:|---:|---:|---:|---:|
| English: "I want a refund for INV-1004" | 28 | 28 | 13 | 9 | 9 | 11 | 40 |
| ₹ symbol | 34 | 36 | 22 | 12 | 11 | 17 | 46 |
| "Rs." instead of ₹ | 37 | 37 | 24 | 14 | 13 | 19 | 48 |
| lakh grouping (₹1,24,500.00 …) | 69 | 71 | 45 | 25 | 25 | 34 | 63 |
| western grouping (₹124,500.00 …) | 68 | 70 | 44 | 23 | 23 | 33 | 62 |
| Hinglish, Latin script | 61 | 61 | 39 | 19 | 17 | 21 | 50 |
| Hindi, Devanagari | 49 | 113 | 111 | 48 | 19 | 45 | 74 |
| the same meaning in English | 56 | 56 | 26 | 14 | 14 | 16 | 45 |
| business ids only | 44 | 44 | 37 | 22 | 22 | 32 | 61 |

What the numbers teach:

* **Script matters more than meaning.** The Devanagari request costs 48 tokens with `cl100k_base`
  but 19 with `o200k_base`; the English translation costs 14 with either. A vocabulary trained with
  more Hindi text has merges for whole Devanagari words (`चाहिए` is one `o200k` token); `cl100k`
  falls back to bytes (each Devanagari letter is 3 UTF-8 bytes). For an Indian business, the choice
  of model changes the cost of the same request by 2.5×.
* **Qwen2.5 splits every digit.** `14,160` is `1 · 4 · , · 1 · 6 · 0` and `INV-1004` is
  `INV · - · 1 · 0 · 0 · 4`. Its pre-tokenizer regex has `\p{N}` (one digit) where GPT-2 has
  `\p{N}+`, a deliberate choice that makes arithmetic more regular and costs more tokens on
  number-heavy text (the "business ids" row: 32 vs 22).
* **₹ is cheaper than "Rs."** in every real tokenizer here, and digit grouping style barely
  matters.
* **The chat template costs ~29 tokens per message.** "I want a refund for INV-1004" is 11 Qwen
  tokens but 40 as a chat message: role markers and special tokens (`<|im_start|>user …
  <|im_end|>`). A one-character message costs 30 prompt tokens.
* **The instructions dominate.** The `understand-v1` system prompt is 619 Qwen tokens; with a
  one-character request Ollama reports 633. A typical request adds 20–50.
* FlowOps' chunker uses `approx_tokens()` (words + punctuation marks) to size chunks; it is a
  sizing heuristic only. Budgets and costs use the server's reported counts.

**Common mistakes.** Estimating tokens as characters ÷ 4 for non-English text (Devanagari is far
worse); forgetting the chat template; assuming two models' token counts are comparable; splitting
text on token boundaries and decoding pieces individually (a multi-byte character split across
tokens decodes as `�`, visible in the Qwen row of the results file).

## 5.3 Embeddings and vector representations

**Token embeddings.** The first layer of a Transformer is a lookup table E of shape
(vocabulary × d_model): token id i becomes row E[i], a vector of d_model numbers (2048 for
Qwen2.5-3B). The table is learned; tokens used in similar contexts end up with similar vectors.
For a sequence of T tokens, the input is a matrix X of shape (T, d_model).

**Contextual representations.** After each block the vectors are rewritten using the rest of the
sequence, so the vector for "refund" in "not a refund" differs from the one in "refund please".
The final hidden states are context-dependent.

**Sentence embeddings** (what retrieval uses, Chapter 7) are a separate kind of model: an encoder
whose token vectors are pooled (e.g. averaged) into one vector per text and trained so that
paraphrases are close and unrelated texts far apart (contrastive training on pairs). FlowOps'
`all-minilm` produces 384 numbers per text.

**Similarity.** For vectors a, b: cosine similarity = (a · b) / (‖a‖ ‖b‖), in [−1, 1]. With
unit-length vectors it is just the dot product. Distance in this space is what "semantic search"
means.

## 5.4 The Transformer architecture

The Transformer (Vaswani et al., 2017) replaced recurrence with **attention**: every position
looks at every other position in one step, so training parallelises across the sequence.

| Variant | Attention | Trained to | Examples | Use |
|---|---|---|---|---|
| **Encoder-only** | bidirectional (each token sees all tokens) | fill in masked tokens | BERT, MiniLM | classification, embeddings (FlowOps' `all-minilm`) |
| **Decoder-only** | causal (each token sees only earlier tokens) | predict the next token | GPT, Llama, Qwen | generation, chat (FlowOps' `qwen2.5:3b`) |
| **Encoder–decoder** | encoder bidirectional; decoder causal + cross-attention to the encoder | map input sequence to output sequence | T5, original Transformer | translation, summarisation |

Modern chat models are decoder-only: one stack, one objective, scales simply.

```mermaid
flowchart TB
  T["token ids (T)"] --> E["embedding lookup → X (T × d_model)"]
  E --> B1
  subgraph B1["decoder block × N (Qwen2.5-3B: N = 36)"]
    direction TB
    N1["RMSNorm"] --> A["causal multi-head self-attention<br/>(RoPE on Q, K)"]
    A --> R1(("add residual"))
    R1 --> N2["RMSNorm"] --> F["feed-forward (SwiGLU)<br/>d_model → d_ff → d_model"]
    F --> R2(("add residual"))
  end
  B1 --> NF["final RMSNorm"] --> L["output projection → logits (T × vocab)"]
  L --> S["softmax at the last position → P(next token)"]
```

*Figure 5.1: a decoder-only Transformer as used by Qwen2.5 (pre-norm). The residual connections
carry each block's input around the sub-layer and add it back.*

## 5.5 Self-attention: Q, K, V and scaled dot-product attention

**Intuition.** To compute a new vector for a token, the model asks: which other tokens matter for
this one, and how much? Each token emits a **query** ("what am I looking for"), a **key** ("what do
I contain") and a **value** ("what I pass on if chosen"). The match between one token's query and
every token's key decides the weights; the output is the weighted sum of the values.

**Mathematics.** With X of shape (T, d_model) and learned matrices W_Q, W_K, W_V of shape
(d_model, d_k):

$$Q = XW_Q,\quad K = XW_K,\quad V = XW_V \qquad (T \times d_k \text{ each})$$

$$\text{Attention}(Q,K,V) = \text{softmax}\!\left(\frac{QK^\top}{\sqrt{d_k}} + M\right)V$$

QKᵀ is (T × T): entry (i, j) is how much token i's query matches token j's key. M is the **causal
mask**: 0 on and below the diagonal, −∞ above it, so after softmax a token gives zero weight to
later tokens (it cannot look at the future it is trying to predict). Softmax runs along each row,
so each row of weights sums to 1. The result is (T × d_k): one context vector per token.

**Worked example, computed** (`experiments/transformer/results.md`; random weights with a fixed
seed, so the numbers show the mechanism, not language). Tokens `Refund`, ` INV`, `-`, `1004`;
T = 4, d_model = 8, d_k = 4.

| Tensor | Shape |
|---|---|
| X | (4, 8) |
| W_Q, W_K, W_V | (8, 4) |
| Q, K, V | (4, 4) |
| QKᵀ/√d_k, A | (4, 4) |
| Z = AV | (4, 4) |

```text
scores after the causal mask             attention weights A = softmax(row)
  0.023    -inf    -inf    -inf            1.000   0.000   0.000   0.000
 -0.180  -0.283    -inf    -inf            0.526   0.474   0.000   0.000
 -0.551   0.282  -0.241    -inf            0.214   0.493   0.292   0.000
 -0.155   0.088  -0.697  -0.357            0.272   0.347   0.158   0.222
```

The first token can only attend to itself (weight 1.000). The last token, `1004`, spreads its
attention: 0.27 on `Refund`, 0.35 on ` INV`, 0.16 on `-`, 0.22 on itself. Every row sums to 1 and
everything above the diagonal is exactly 0 (both asserted by the script).

**Why divide by √d_k.** If the components of q and k are independent with variance 1, then q · k
has variance d_k: the scores grow with the head width. Measured over 10,000 random pairs with
d = 512: standard deviation **22.7** raw, **1.00** after dividing by √512. Softmax of large scores
is nearly one-hot: on 8 such scores it put **1.000** on the largest raw score versus **0.301** after
scaling. A one-hot softmax has near-zero gradient for every other position, so learning stalls;
scaling keeps attention soft and trainable.

**Cost.** QKᵀ is T × T: compute and memory grow with the square of the sequence length. Doubling a
prompt quadruples attention work. This is why context windows are limited and long prompts are
slow (§5.12). (FlashAttention computes the same result in tiles without materialising the T × T
matrix; it changes speed and memory, not the mathematics.)

## 5.6 Multi-head attention

One head learns one notion of relevance. **Multi-head attention** runs h heads in parallel, each
with its own W_Q, W_K, W_V of width d_k = d_model / h, concatenates their outputs (T × h·d_k =
T × d_model) and mixes them with W_O (d_model × d_model):

$$\text{MHA}(X) = \text{Concat}(\text{head}_1, \dots, \text{head}_h)\,W_O$$

Different heads specialise (one may track the previous token, another the subject of the
sentence, another matching brackets). Qwen2.5-3B: h = 16 query heads of width 128.

**Grouped-query attention (GQA).** Qwen2.5-3B has 16 query heads but only **2** key/value heads;
each K/V head is shared by 8 query heads. Quality stays close to full multi-head attention, while
the K and V tensors that must be cached during generation shrink 8×. Computed for this model at
16-bit precision: K and V for one token across all 36 layers take 2 × 36 × 2 × 128 × 2 bytes =
**36,864 bytes**; with 16 KV heads it would be 294,912. A full 32,768-token context needs about
1.2 GB of KV cache with GQA and 9.7 GB without, on a GPU with 4 GB. (Multi-query attention is
the extreme case: one shared K/V head.)

## 5.7 Positional encoding

Attention by itself is **permutation-invariant**: shuffle the tokens and each token's output is
the same set of weighted values. Word order must be injected.

* **Sinusoidal** (original Transformer): add a fixed vector with
  PE(pos, 2i) = sin(pos / 10000^{2i/d}), PE(pos, 2i+1) = cos(pos / 10000^{2i/d}). Each dimension
  pair is a wave of a different frequency, so relative offsets are linear functions of the
  encodings.
* **Learned absolute** (GPT-2, BERT): a trainable embedding per position; cannot go beyond the
  trained length.
* **RoPE, rotary position embedding** (Llama, Qwen): instead of adding a vector, **rotate** each
  2-D pair of components of q and k by an angle proportional to the position. The dot product of a
  rotated q at position m and a rotated k at position n then depends only on m − n: attention sees
  **relative** position, applied inside every layer. The base (Qwen2.5: 1,000,000 instead of the
  usual 10,000) sets the slowest rotation frequency; a larger base keeps distant positions
  distinguishable, which supports long contexts.

## 5.8 Feed-forward networks, residual connections, layer normalisation

**Feed-forward network (FFN).** After attention mixes information *between* tokens, the FFN
transforms each token *independently*: expand to d_ff, apply a non-linearity, project back.
Classic: FFN(x) = W₂ · GELU(W₁x). Qwen2.5 uses **SwiGLU**: FFN(x) = W_down(SiLU(W_gate x) ⊙
W_up x), with d_ff = 11,008, i.e. three matrices, which is why the parameter count of §5.1 has
3 × 2048 × 11,008 per block. FFNs hold about two-thirds of the parameters and are where much
factual association is thought to be stored.

**Residual connections.** Each sub-layer's output is *added* to its input: x ← x + Sublayer(x).
Gradients then have a direct path through 36 blocks, which makes deep networks trainable; each
block learns a correction to a running "residual stream" rather than a whole new representation.

**Layer normalisation.** Normalises each token's vector to zero mean and unit variance across its
d_model components, then scales and shifts with learned parameters: keeps activations in a stable
range. **RMSNorm** (Qwen, Llama) skips the mean subtraction and divides by the root mean square:
cheaper, works as well. **Pre-norm** (normalise *before* each sub-layer, Figure 5.1) is now
standard; the original **post-norm** (after the residual addition) is harder to train deep.

## 5.9 One block, with shapes

For a T-token input to one Qwen2.5-3B block (batch size 1):

| Step | Operation | Shape |
|---|---|---|
| input | residual stream x | (T, 2048) |
| norm | RMSNorm(x) | (T, 2048) |
| projections | Q = hW_Q; K = hW_K; V = hW_V | Q (T, 16, 128); K, V (T, 2, 128) |
| positions | RoPE rotates Q and K | unchanged |
| scores | per query head: QKᵀ/√128 + causal mask | (16, T, T) |
| weights | softmax over the last axis | (16, T, T) |
| mix | weights × V (each K/V head shared by 8 query heads) | (T, 16, 128) → (T, 2048) |
| output | × W_O, then x ← x + result | (T, 2048) |
| FFN | RMSNorm → SwiGLU 2048 → 11,008 → 2048, then x ← x + result | (T, 2048) |

After 36 blocks and a final RMSNorm, the output projection (the embedding table transposed)
turns each position's 2048 numbers into 151,936 **logits**, one per vocabulary entry.

## 5.10 Autoregressive generation, pretraining and instruction tuning

**Training objective.** Given a text x_1..x_T, the model outputs logits at every position at once
(the causal mask makes this legitimate), and the loss is the average cross-entropy of the true
next token:

$$\mathcal{L} = -\frac{1}{T}\sum_{t=1}^{T} \log P_\theta(x_t \mid x_{<t})$$

Minimising it is maximum-likelihood training. "Perplexity" is exp(ℒ): roughly how many tokens
the model is choosing between on average.

**Pretraining** runs this objective over trillions of tokens of web text, books and code. The
result is a *base model*: it continues text; it does not reliably answer questions.

**Instruction tuning (SFT).** Further training on (instruction, good response) pairs formatted
with a chat template, so the model learns the assistant role. The template's special tokens are
the ~29 tokens per message measured in §5.2.

**Preference tuning / alignment.** RLHF (train a reward model on human preference comparisons,
then optimise the model against it with reinforcement learning) or DPO (optimise directly on
preference pairs without a separate reward model). This shapes helpfulness, refusals and style.
Ollama's `qwen2.5:3b` is the *Instruct* variant (`general.finetune: Instruct`).

**Autoregressive generation.** At inference the model runs the prompt, takes the logits at the
last position, picks one token (§5.11), appends it, and repeats until an end-of-sequence token or
the output budget (`max_tokens`). Each output token needs one more forward pass, so output tokens
are slower and pricier than input tokens.

## 5.11 Inference: logits, softmax, temperature, top-k, top-p

The logits z become probabilities with a temperature-scaled softmax:

$$p_i = \frac{e^{z_i / \tau}}{\sum_j e^{z_j / \tau}}$$

Computed in `attention_toy.py` for six candidate tokens with logits refund 3.2, replacement 2.9,
credit 1.5, escalate 0.8, unknown 0.2, banana −2.0:

| Temperature τ | refund | replacement | credit | escalate | unknown | banana |
|---|---:|---:|---:|---:|---:|---:|
| 0.2 | 0.817 | 0.182 | 0.000 | 0.000 | 0.000 | 0.000 |
| 0.7 | 0.560 | 0.365 | 0.049 | 0.018 | 0.008 | 0.000 |
| 1.0 | 0.483 | 0.358 | 0.088 | 0.044 | 0.024 | 0.003 |
| 1.5 | 0.399 | 0.326 | 0.128 | 0.080 | 0.054 | 0.012 |

* **Temperature** sharpens (τ < 1) or flattens (τ > 1) the distribution. τ → 0 is **greedy
  decoding**: always the argmax (`refund`). Servers treat temperature 0 as greedy.
* **Top-k** keeps the k most likely tokens and renormalises. k = 3 at τ = 1: refund 0.520,
  replacement 0.385, credit 0.095. Fixed k is crude: too many candidates when the model is sure,
  too few when it is not.
* **Top-p (nucleus)** keeps the smallest set whose cumulative probability reaches p. At τ = 1 the
  cumulative mass is 0.483, 0.841, 0.929, …; p = 0.8 keeps 2 tokens (refund 0.574, replacement
  0.426). The set adapts to the model's confidence.
* Sampling order in most servers: logits → temperature → top-k → top-p → sample.

**FlowOps uses temperature 0** for every task (`LlmRequest.temperature = 0.0`): these are
extraction and choice tasks where the most likely answer is wanted. (The Anthropic adapter sends
no temperature because current Claude models reject sampling parameters; it sets `effort: low`
instead.) Constrained decoding (§6.3) works at this step too: before sampling, the server sets the
logits of grammar-violating tokens to −∞.

## 5.12 Context windows, the KV cache, and why determinism cannot be assumed

**Context window.** The maximum number of tokens (prompt + output) the model can attend over:
32,768 for Qwen2.5-3B. Beyond it, input must be truncated or summarised. Two practical limits
arrive earlier: attention cost grows quadratically (§5.5), and models use information in the
middle of a long context less reliably than at the start or end ("lost in the middle"). The
server may also run with a smaller window than the model supports, to save memory.

**KV cache.** During generation, the keys and values of earlier tokens do not change, so the
server stores them and each new token computes only its own Q, K, V: one new row instead of
re-running the whole prefix. This is why the first output token waits for the whole prompt to be
processed (*prefill*, compute-bound) and later tokens come at a steady rate (*decode*,
memory-bandwidth-bound). The cache size per token is what GQA shrinks (§5.6). **Prompt caching**
by providers is the same idea across requests: reuse the KV cache of an identical prompt prefix
(§6.9).

**Determinism.** Greedy decoding is deterministic *in exact arithmetic*. On a GPU, floating-point
addition is not associative, and the order of additions can change with batch composition, kernel
choice or hardware, so two near-tied logits can swap. FlowOps measured this: the same request,
same model, same prompt (identical `request_hash`) at temperature 0 returned `preference: null`
in one run and `replacement` in the next (§6.10); the LangChain comparison scored a different
number of correct preferences in two runs of the same script (§8.5). Consequences: never assume a
model's output is reproducible; test with scripted clients; benchmark with repeated runs.

## 5.13 Hallucinations: causes and defences

**Definition.** Output that is fluent and plausible but not supported by the input or by fact.

**Causes.**

* The objective rewards *likely* text, not *true* text; a confident-sounding guess is likely.
* Knowledge in weights is compressed and lossy; rare facts are poorly stored.
* The model cannot tell "I know this" from "this sounds right" (it has no built-in uncertainty
  signal that is reliably calibrated).
* Instruction tuning rewards answering; saying "I don't know" is rarer in the data.
* Pattern completion from the prompt: given `HDFC-NEFT-90001` and asked for invoice numbers, a
  model produced `INV-90001` (measured with LangChain's `json_mode`, §8.5).

**Defences, and which FlowOps uses.**

| Defence | FlowOps |
|---|---|
| Don't ask the model for facts it cannot know: pass the facts in | yes: records come from the database; the model only extracts and chooses |
| Closed outputs: enums, offered ids | yes: `Intent`, `Remedy`, `with_choice_enum` |
| Grounding checks: every extracted id must occur in the source | yes: `check_understanding`, `unsupported_in_outcome` |
| Allow "unknown" / null | yes: `intent: unknown`, `choice_id: null` → human |
| Retrieval with citations | retrieval yes; citations in prompts not built (Chapter 7 §7.9) |
| Deterministic fallback | yes: rule parser, standard rule, template |
| Never let output act without checks | yes: policy engine, approvals, ToolExecutor |

## 5.14 One FlowOps request, from text to validated JSON

1. Text: `Customer wants a refund on INV-1001`.
2. `understand` renders the 619-token `understand-v1` system prompt and fences the request.
3. The server applies the chat template (~29 tokens per message) and tokenizes; Qwen splits
   `1001` into four digit tokens. Total prompt: ~660 tokens (measured: 660 for the Hinglish
   request in §6.10).
4. Embedding lookup → X (660, 2048). 36 blocks of RMSNorm, GQA attention with RoPE, SwiGLU, each
   adding to the residual stream; the KV cache is filled during prefill.
5. Logits (151,936) at the last position; the JSON-schema grammar masks invalid tokens;
   temperature 0 picks the argmax; append; repeat for ~40–60 output tokens.
6. The adapter returns the text and token usage; `call_structured` parses JSON, validates against
   `Understanding`, checks that `INV-1001` occurs in the request.
7. The validated value becomes a `Parsed` object, the same shape the rule parser returns, and an
   `llm_calls` row records tokens, latency, cost, hash and the redacted output.

Steps 3–5 are the model; FlowOps owns 1–2 and 6–7.

## 5.15 Common mistakes

* "Temperature 0 means reproducible": not on real hardware (§5.12).
* Counting characters instead of tokens, especially for Indian-language text.
* Believing the model "knows" your data: it only knows what is in its prompt.
* Treating a longer context as free: cost is quadratic in attention and quality drops in the middle.
* Confusing the chat model with the embedding model (different architectures, different jobs).

## 5.16 Interview questions for this chapter

1. *Write the attention formula and explain each part.* softmax(QKᵀ/√d_k + M)V: query–key match
   scores, scaled to keep softmax soft, causal mask hides the future, weights sum to 1 per row,
   output mixes values.
2. *Why √d_k?* q · k has variance d_k for unit-variance components; measured std 22.7 at d = 512
   versus 1.00 scaled. Unscaled softmax saturates and gradients vanish.
3. *What is the KV cache and what does GQA change?* Stored keys and values of earlier tokens so
   each new token is one row of work. GQA shares K/V heads across query heads: Qwen2.5-3B needs
   36 KB per token instead of 288 KB.
4. *Encoder vs decoder?* Bidirectional attention for understanding/embeddings (MiniLM) vs causal
   attention for generation (Qwen). Encoder–decoder adds cross-attention.
5. *Why does Hindi cost more tokens?* Byte-level BPE falls back to bytes for scripts under-
   represented in its training data; Devanagari is 3 bytes per letter. Measured: 48 tokens with
   cl100k, 19 with o200k, 14 for the English translation.
6. *Temperature vs top-k vs top-p?* Temperature reshapes the distribution; top-k keeps a fixed
   number of candidates; top-p keeps the smallest set reaching a probability mass.
7. *Why do LLMs hallucinate, and how does FlowOps contain it?* Likelihood, not truth, is trained.
   FlowOps passes facts in, closes outputs, checks grounding, allows "unknown", falls back, and never
   lets output act unchecked.
8. *How would you check a parameter count?* From the shapes: embeddings + per-block attention and
   FFN matrices × layers (+ biases and norms). For Qwen2.5-3B it matches the server's
   3,085,938,688 exactly.
9. *What is RoPE?* Rotating q and k component pairs by position-dependent angles so their dot
   product depends on relative position; applied in every layer.
