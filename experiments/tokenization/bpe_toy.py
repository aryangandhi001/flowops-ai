"""A byte-level BPE tokenizer written from scratch, to see the mechanism (handbook Chapter 5).

This is the algorithm GPT-2, cl100k/o200k and Qwen2.5 use, minus the engineering: real
tokenizers train on terabytes, have ~100k-150k merges and special tokens, and are written in Rust.

Training:
  1. Pre-tokenize: split text into "words" with a regex, so merges never cross a word boundary
     (" refund" and "refund," share the piece "refund" but not the comma).
  2. Start every word as its UTF-8 *bytes*. 256 base tokens cover every possible string, so there
     is never an unknown token; "₹" is 3 bytes (E2 82 B9) and costs 3 tokens until merged.
  3. Repeatedly count adjacent token pairs over the corpus (weighted by word frequency), merge the
     most frequent pair into a new token, and record the merge. Stop after N merges.

Encoding: split into words, then apply the recorded merges in the order they were learned (rank
order). Decoding: concatenate each token's bytes and decode UTF-8.

Run:  python tokenization/bpe_toy.py   (trains on benchmark/datasets/policy_docs)
"""

import itertools
from collections import Counter
from pathlib import Path

import regex

# GPT-2's pre-tokenization pattern: contractions, letter runs with an optional leading space,
# number runs, punctuation runs, whitespace. \p{L} / \p{N} are Unicode classes (needs `regex`).
PRETOKENIZE = regex.compile(
    r"""'s|'t|'re|'ve|'m|'ll|'d| ?\p{L}+| ?\p{N}+| ?[^\s\p{L}\p{N}]+|\s+(?!\S)|\s+""")

Pair = tuple[int, int]


def words(text: str) -> list[bytes]:
    return [w.encode("utf-8") for w in PRETOKENIZE.findall(text)]


class ByteBPE:
    def __init__(self) -> None:
        self.merges: dict[Pair, int] = {}                     # pair -> new token id (= rank)
        self.vocab: dict[int, bytes] = {i: bytes([i]) for i in range(256)}

    def train(self, text: str, num_merges: int) -> None:
        # Each distinct word is a tuple of token ids; its count weights every pair in it.
        corpus: Counter[tuple[int, ...]] = Counter(tuple(w) for w in words(text))
        for _ in range(num_merges):
            pairs: Counter[Pair] = Counter()
            for word, freq in corpus.items():
                for pair in itertools.pairwise(word):
                    pairs[pair] += freq
            if not pairs:
                break
            best, count = pairs.most_common(1)[0]
            if count < 2:                                     # nothing left worth merging
                break
            new_id = 256 + len(self.merges)
            self.merges[best] = new_id
            self.vocab[new_id] = self.vocab[best[0]] + self.vocab[best[1]]
            corpus = Counter({_merge(w, best, new_id): f for w, f in corpus.items()})

    def encode(self, text: str) -> list[int]:
        out: list[int] = []
        for word in words(text):
            ids = list(word)
            while len(ids) > 1:
                # the earliest-learned merge present in this word is applied first
                ranked = [(self.merges[p], p) for p in itertools.pairwise(ids)
                          if p in self.merges]
                if not ranked:
                    break
                new_id, pair = min(ranked)
                ids = list(_merge(tuple(ids), pair, new_id))
            out.extend(ids)
        return out

    def decode(self, ids: list[int]) -> str:
        return b"".join(self.vocab[i] for i in ids).decode("utf-8", errors="replace")

    def pieces(self, text: str) -> list[str]:
        return [self.vocab[i].decode("utf-8", errors="backslashreplace") for i in self.encode(text)]


def _merge(word: tuple[int, ...], pair: Pair, new_id: int) -> tuple[int, ...]:
    out: list[int] = []
    i = 0
    while i < len(word):
        if i + 1 < len(word) and (word[i], word[i + 1]) == pair:
            out.append(new_id)
            i += 2
        else:
            out.append(word[i])
            i += 1
    return tuple(out)


REPO = Path(__file__).resolve().parents[2]


def policy_corpus() -> str:
    docs = sorted((REPO / "benchmark/datasets/policy_docs").glob("*.md"))
    return "\n".join(p.read_text(encoding="utf-8") for p in docs if p.name != "README.md")


def trained(num_merges: int = 500) -> ByteBPE:
    bpe = ByteBPE()
    bpe.train(policy_corpus(), num_merges)
    return bpe


if __name__ == "__main__":
    bpe = trained()
    print(f"trained {len(bpe.merges)} merges on {len(policy_corpus()):,} characters of policy text")
    print("first 15 merges:", [bpe.vocab[256 + i].decode("utf-8", "replace")
                               for i in range(15)])
    for s in ["Refund ₹14,160 for INV-1004", "refund", "replacement", "₹"]:
        ids = bpe.encode(s)
        assert bpe.decode(ids) == s, "round trip must be lossless"
        print(f"{s!r}: {len(ids)} tokens {bpe.pieces(s)}")
