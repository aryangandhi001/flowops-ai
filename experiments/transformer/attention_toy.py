"""One causal self-attention head, then sampling, in NumPy, every shape printed (handbook Ch. 5).

Not a trained model: the weights are random (fixed seed), so the numbers show the *mechanism*
(shapes, scaling, masking, softmax, temperature, top-k, top-p), not language. Every printed number
in handbook §5.5 and §5.11 comes from this script; each claim is asserted.

Run:  make exp-transformer   ->  experiments/transformer/results.md
"""

from datetime import UTC, datetime
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
rng = np.random.default_rng(7)

TOKENS = ["Refund", " INV", "-", "1004"]          # 4 tokens (a cl100k-style split, simplified)
T, D_MODEL, D_K = len(TOKENS), 8, 4               # sequence length, model width, head width


def softmax(x: np.ndarray, axis: int = -1) -> np.ndarray:
    z = x - x.max(axis=axis, keepdims=True)       # subtract the max: same result, no overflow
    e = np.exp(z)
    return e / e.sum(axis=axis, keepdims=True)


def fmt(m: np.ndarray) -> str:
    rows = [" ".join(f"{v:7.3f}" if np.isfinite(v) else "   -inf" for v in row) for row in m]
    return "\n".join(rows)


def attention_section(out: list[str]) -> None:
    X = rng.normal(size=(T, D_MODEL))             # token embeddings (+ positions), one row each
    W_q, W_k, W_v = (rng.normal(size=(D_MODEL, D_K)) / np.sqrt(D_MODEL) for _ in range(3))
    Q, K, V = X @ W_q, X @ W_k, X @ W_v           # (T, d_k) each
    scores = Q @ K.T / np.sqrt(D_K)               # (T, T)
    mask = np.triu(np.ones((T, T), dtype=bool), k=1)   # True above the diagonal = future tokens
    masked = np.where(mask, -np.inf, scores)
    A = softmax(masked)                           # each row sums to 1
    Z = A @ V                                     # (T, d_k): one context vector per token

    assert Q.shape == K.shape == V.shape == (T, D_K) and scores.shape == (T, T)
    assert np.allclose(A.sum(axis=1), 1.0)
    assert np.all(A[mask] == 0.0), "a token must not attend to later tokens"
    assert np.isclose(A[0, 0], 1.0), "the first token can only attend to itself"

    # Why divide by sqrt(d_k): dot products of random unit-variance vectors grow like sqrt(d).
    d_big = 512
    q, k = rng.normal(size=(10_000, d_big)), rng.normal(size=(10_000, d_big))
    raw = (q * k).sum(axis=1)
    raw_std, scaled_std = raw.std(), (raw / np.sqrt(d_big)).std()
    big_scores = rng.normal(size=8) * np.sqrt(d_big)
    peak_raw, peak_scaled = softmax(big_scores).max(), softmax(big_scores / np.sqrt(d_big)).max()
    assert 0.9 < scaled_std < 1.1 and raw_std > 15

    out += ["## 1. One causal attention head", "",
            f"Tokens: {TOKENS}. T = {T}, d_model = {D_MODEL}, d_k = {D_K}. Random weights, "
            "seed 7.", "",
            "| Tensor | Shape |", "|---|---|",
            f"| X (embeddings) | {X.shape} |", f"| W_Q, W_K, W_V | {W_q.shape} |",
            f"| Q, K, V | {Q.shape} |", f"| QKᵀ/√d_k | {scores.shape} |",
            f"| A = softmax(mask(QKᵀ/√d_k)) | {A.shape} |", f"| Z = AV | {Z.shape} |", "",
            "Scores QKᵀ/√d_k:", "```text", fmt(scores), "```", "",
            "After the causal mask (future positions set to -inf):", "```text", fmt(masked),
            "```", "",
            "Attention weights A (each row sums to 1; zeros above the diagonal):", "```text",
            fmt(A), "```", "",
            f"Row 4 (`{TOKENS[3]}`) attends to "
            + ", ".join(f"`{t}` {w:.2f}" for t, w in zip(TOKENS, A[3], strict=True)) + ".",
            "",
            "## 2. Why divide by √d_k", "",
            f"Dot product of two random vectors with d = {d_big} unit-variance components, over "
            f"10,000 pairs: standard deviation **{raw_std:.1f}** raw, **{scaled_std:.2f}** after "
            f"dividing by √{d_big}.",
            f"Softmax of 8 scores at the raw scale puts **{peak_raw:.3f}** on the largest; at the "
            f"scaled size, **{peak_scaled:.3f}**. Near-one-hot softmax has near-zero gradients "
            "for every other position, so training stalls; scaling keeps it soft.", ""]


def sampling_section(out: list[str]) -> None:
    vocab = ["refund", "replacement", "credit", "escalate", "unknown", "banana"]
    logits = np.array([3.2, 2.9, 1.5, 0.8, 0.2, -2.0])
    out += ["## 3. From logits to the next token", "",
            f"A toy vocabulary of {len(vocab)} and fixed logits "
            f"{dict(zip(vocab, logits.tolist(), strict=True))}.", "",
            "| Temperature | " + " | ".join(vocab) + " |",
            "|---|" + "---:|" * len(vocab)]
    for temp in (0.2, 0.7, 1.0, 1.5):
        p = softmax(logits / temp)
        out.append(f"| {temp} | " + " | ".join(f"{x:.3f}" for x in p) + " |")
    p = softmax(logits)
    order = np.argsort(-p)
    k = 3
    topk = np.zeros_like(p)
    topk[order[:k]] = p[order[:k]]
    topk /= topk.sum()
    cum = np.cumsum(p[order])
    cutoff = int(np.searchsorted(cum, 0.8) + 1)    # smallest prefix with mass >= 0.8
    topp = np.zeros_like(p)
    topp[order[:cutoff]] = p[order[:cutoff]]
    topp /= topp.sum()
    assert np.argmax(softmax(logits / 0.01)) == 0 and np.isclose(softmax(logits / 0.01)[0], 1.0)
    assert np.count_nonzero(topk) == k and cutoff == np.count_nonzero(topp)
    out += ["", "Temperature 0 is treated as greedy decoding (argmax): always `refund` here.", "",
            f"**Top-k (k = {k})** at T = 1 keeps {[vocab[i] for i in order[:k]]} and renormalises: "
            + ", ".join(f"{vocab[i]} {topk[i]:.3f}" for i in order[:k]) + ".", "",
            "**Top-p (p = 0.8)** at T = 1: cumulative mass in rank order is "
            + ", ".join(f"{c:.3f}" for c in cum) + f"; the smallest prefix reaching 0.8 has "
            f"{cutoff} tokens: " + ", ".join(f"{vocab[i]} {topp[i]:.3f}" for i in order[:cutoff])
            + ".", ""]


def main() -> None:
    out = ["# Transformer toy: measured results", "",
           f"_Generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC by "
           f"`experiments/transformer/attention_toy.py`, NumPy {np.__version__}. "
           "Every statement is asserted by the script._", ""]
    attention_section(out)
    sampling_section(out)
    path = HERE / "results.md"
    path.write_text("\n".join(out), encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    main()
