# Transformer toy: measured results

_Generated 2026-11-13 18:48 UTC by `experiments/transformer/attention_toy.py`, NumPy 2.5.4. Every statement is asserted by the script._

## 1. One causal attention head

Tokens: ['Refund', ' INV', '-', '1004']. T = 4, d_model = 8, d_k = 4. Random weights, seed 7.

| Tensor | Shape |
|---|---|
| X (embeddings) | (4, 8) |
| W_Q, W_K, W_V | (8, 4) |
| Q, K, V | (4, 4) |
| QKᵀ/√d_k | (4, 4) |
| A = softmax(mask(QKᵀ/√d_k)) | (4, 4) |
| Z = AV | (4, 4) |

Scores QKᵀ/√d_k:
```text
  0.023  -0.361   0.509   0.532
 -0.180  -0.283   0.308   0.322
 -0.551   0.282  -0.241   0.002
 -0.155   0.088  -0.697  -0.357
```

After the causal mask (future positions set to -inf):
```text
  0.023    -inf    -inf    -inf
 -0.180  -0.283    -inf    -inf
 -0.551   0.282  -0.241    -inf
 -0.155   0.088  -0.697  -0.357
```

Attention weights A (each row sums to 1; zeros above the diagonal):
```text
  1.000   0.000   0.000   0.000
  0.526   0.474   0.000   0.000
  0.214   0.493   0.292   0.000
  0.272   0.347   0.158   0.222
```

Row 4 (`1004`) attends to `Refund` 0.27, ` INV` 0.35, `-` 0.16, `1004` 0.22.

## 2. Why divide by √d_k

Dot product of two random vectors with d = 512 unit-variance components, over 10,000 pairs: standard deviation **22.7** raw, **1.00** after dividing by √512.
Softmax of 8 scores at the raw scale puts **1.000** on the largest; at the scaled size, **0.301**. Near-one-hot softmax has near-zero gradients for every other position, so training stalls; scaling keeps it soft.

## 3. From logits to the next token

A toy vocabulary of 6 and fixed logits {'refund': 3.2, 'replacement': 2.9, 'credit': 1.5, 'escalate': 0.8, 'unknown': 0.2, 'banana': -2.0}.

| Temperature | refund | replacement | credit | escalate | unknown | banana |
|---|---:|---:|---:|---:|---:|---:|
| 0.2 | 0.817 | 0.182 | 0.000 | 0.000 | 0.000 | 0.000 |
| 0.7 | 0.560 | 0.365 | 0.049 | 0.018 | 0.008 | 0.000 |
| 1.0 | 0.483 | 0.358 | 0.088 | 0.044 | 0.024 | 0.003 |
| 1.5 | 0.399 | 0.326 | 0.128 | 0.080 | 0.054 | 0.012 |

Temperature 0 is treated as greedy decoding (argmax): always `refund` here.

**Top-k (k = 3)** at T = 1 keeps ['refund', 'replacement', 'credit'] and renormalises: refund 0.520, replacement 0.385, credit 0.095.

**Top-p (p = 0.8)** at T = 1: cumulative mass in rank order is 0.483, 0.841, 0.929, 0.973, 0.997, 1.000; the smallest prefix reaching 0.8 has 2 tokens: refund 0.574, replacement 0.426.
