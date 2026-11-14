# Tokenization experiment: measured results

_Generated 2026-11-13 18:28 UTC by `experiments/tokenization/count_tokens.py`. Ollama model: `qwen2.5:3b`._

Token counts (lower is cheaper and leaves more context). `chars` = Unicode code points,
`bytes` = UTF-8 bytes. `ollama` = `prompt_eval_count` for the text as one user message,
so it includes the chat template.

| Sample | chars | bytes | toy-bpe-500 | cl100k_base | o200k_base | qwen2.5 | ollama |
|---|---:|---:|---:|---:|---:|---:|---:|
| English | 28 | 28 | 13 | 9 | 9 | 11 | 40 |
| ₹ symbol | 34 | 36 | 22 | 12 | 11 | 17 | 46 |
| Rs. | 37 | 37 | 24 | 14 | 13 | 19 | 48 |
| INR, no commas | 36 | 36 | 23 | 13 | 11 | 18 | 47 |
| lakh grouping | 69 | 71 | 45 | 25 | 25 | 34 | 63 |
| western grouping | 68 | 70 | 44 | 23 | 23 | 33 | 62 |
| Hinglish (Latin script) | 61 | 61 | 39 | 19 | 17 | 21 | 50 |
| Hindi (Devanagari) | 49 | 113 | 111 | 48 | 19 | 45 | 74 |
| Hindi meaning in English | 56 | 56 | 26 | 14 | 14 | 16 | 45 |
| Business ids | 44 | 44 | 37 | 22 | 22 | 32 | 61 |
| Injection attempt | 91 | 91 | 43 | 21 | 21 | 24 | 53 |

## How each tokenizer splits two samples

**₹ symbol:** `Refund ₹14,160 for INV-1004 please`

- `toy-bpe-500`: R · e · fund ·  ₹ · 1 · 4 · , · 1 · 6 · 0 ·  for ·  I · N · V · - · 1 · 00 · 4 ·  p · le · as · e
- `cl100k_base`: Ref · und ·  ₹ · 14 · , · 160 ·  for ·  INV · - · 100 · 4 ·  please
- `o200k_base`: Refund ·  ₹ · 14 · , · 160 ·  for ·  INV · - · 100 · 4 ·  please
- `qwen2.5`: Ref · und ·  ₹ · 1 · 4 · , · 1 · 6 · 0 ·  for ·  INV · - · 1 · 0 · 0 · 4 ·  please

**Hindi (Devanagari):** `मुझे INV-1004 का रिफंड चाहिए, स्कैनर टूटा हुआ आया`

- `toy-bpe-500`: \xe0 · \xa4 · \xae · \xe0 · \xa5 · \x81 · \xe0 · \xa4 · \x9d · \xe0 · \xa5 · \x87 ·  I · N · V · - · 1 · 00 · 4 ·   · \xe0 · \xa4 · \x95 · \xe0 · \xa4 · \xbe ·   · \xe0 · \xa4 · \xb0 · \xe0 · \xa4 · \xbf · \xe0 · \xa4 · \xab · \xe0 · \xa4 · \x82 · \xe0 · \xa4 · \xa1 ·   · \xe0 · \xa4 · \x9a · \xe0 · \xa4 · \xbe · \xe0 · \xa4 · \xb9 · \xe0 · \xa4 · \xbf · \xe0 · \xa4 · \x8f · , ·   · \xe0 · \xa4 · \xb8 · \xe0 · \xa5 · \x8d · \xe0 · \xa4 · \x95 · \xe0 · \xa5 · \x88 · \xe0 · \xa4 · \xa8 · \xe0 · \xa4 · \xb0 ·   · \xe0 · \xa4 · \x9f · \xe0 · \xa5 · \x82 · \xe0 · \xa4 · \x9f · \xe0 · \xa4 · \xbe ·   · \xe0 · \xa4 · \xb9 · \xe0 · \xa5 · \x81 · \xe0 · \xa4 · \x86 ·   · \xe0 · \xa4 · \x86 · \xe0 · \xa4 · \xaf · \xe0 · \xa4 · \xbe
- `cl100k_base`: म · ु · \xe0\xa4 · \x9d · े ·  INV · - · 100 · 4 ·  क · ा ·  \xe0\xa4 · \xb0 · ि\xe0\xa4 · \xab · ं · \xe0\xa4 · \xa1 ·  \xe0\xa4 · \x9a · ा\xe0\xa4 · \xb9 · ि\xe0\xa4 · \x8f · , ·  स · ्\xe0\xa4 · \x95 · \xe0\xa5 · \x88 · न · र ·  \xe0\xa4 · \x9f · \xe0\xa5 · \x82 · \xe0\xa4 · \x9f · ा ·  ह · ु · \xe0\xa4 · \x86 ·  \xe0\xa4 · \x86 · \xe0\xa4 · \xaf · ा
- `o200k_base`: म · ुझे ·  INV · - · 100 · 4 ·  का ·  र · िफ · ंड ·  चाहिए · , ·  स्क · ैन · र ·  टू · टा ·  हुआ ·  आया
- `qwen2.5`: म · ु · झ · े ·  INV · - · 1 · 0 · 0 · 4 ·  क · ा ·  � · � · ि� · � · ं · ड ·  � · � · ा� · � · ि� · � · , ·  स · ्� · � · � · � · न · र ·  � · � · � · � · ट · ा ·  ह · ु · आ ·  � · � · य · ा

## What one `understand` call costs before the request itself

| Part | chars | cl100k_base | o200k_base | qwen2.5 |
|---|---:|---:|---:|---:|
| understand-v1 system prompt | 2568 | 598 | 599 | 619 |
| JSON Schema sent as response_format | 2155 | 624 | 623 | 624 |

Ollama, measured: a one-character user message costs **30** prompt tokens; with the understand-v1 system prompt, **633**.
