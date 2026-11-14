# References

Checked for reachability on each release build. Official documentation and standards come first;
papers are added with the chapters that use them (Phases 4–6).

## Official documentation
- FastAPI: https://fastapi.tiangolo.com/
- Pydantic: https://docs.pydantic.dev/latest/
- SQLAlchemy 2.0: https://docs.sqlalchemy.org/en/20/
- Alembic: https://alembic.sqlalchemy.org/en/latest/
- PostgreSQL 16, constraints: https://www.postgresql.org/docs/16/ddl-constraints.html
- PostgreSQL 16, partial indexes: https://www.postgresql.org/docs/16/indexes-partial.html
- PostgreSQL 16, transaction isolation: https://www.postgresql.org/docs/16/transaction-iso.html
- PostgreSQL 16, MVCC: https://www.postgresql.org/docs/16/mvcc-intro.html
- PostgreSQL 16, pg_trgm: https://www.postgresql.org/docs/16/pgtrgm.html
- pgvector: https://github.com/pgvector/pgvector
- structlog: https://www.structlog.org/en/stable/
- PyJWT: https://pyjwt.readthedocs.io/en/stable/
- uv: https://docs.astral.sh/uv/
- LangChain (Python): https://python.langchain.com/
- LangGraph (Python), used for Config C: https://github.com/langchain-ai/langgraph
- tiktoken: https://github.com/openai/tiktoken
- Hugging Face tokenizers: https://github.com/huggingface/tokenizers
- llama.cpp GBNF grammars (what JSON-Schema constrained decoding compiles to): https://github.com/ggml-org/llama.cpp/blob/master/grammars/README.md

## Standards
- RFC 9457, Problem Details for HTTP APIs: https://www.rfc-editor.org/rfc/rfc9457
- RFC 7519, JSON Web Token: https://www.rfc-editor.org/rfc/rfc7519
- RFC 8725, JWT Best Current Practices: https://www.rfc-editor.org/rfc/rfc8725

## Security
- OWASP Top 10 for LLM Applications: https://genai.owasp.org/llm-top-10/

## Patterns
- Transactional outbox (Chris Richardson): https://microservices.io/patterns/data/transactional-outbox.html

## Papers (Phase 4: Chapters 5–8)
- Vaswani et al., 2017. Attention Is All You Need. https://arxiv.org/abs/1706.03762
- Sennrich, Haddow, Birch, 2016. Neural Machine Translation of Rare Words with Subword Units (BPE). https://arxiv.org/abs/1508.07909
- Su et al., 2021. RoFormer: Enhanced Transformer with Rotary Position Embedding. https://arxiv.org/abs/2104.09864
- Ainslie et al., 2023. GQA: Training Generalized Multi-Query Transformer Models. https://arxiv.org/abs/2305.13245
- Shazeer, 2020. GLU Variants Improve Transformer (SwiGLU). https://arxiv.org/abs/2002.05202
- Zhang, Sennrich, 2019. Root Mean Square Layer Normalization. https://arxiv.org/abs/1910.07467
- Dao et al., 2022. FlashAttention. https://arxiv.org/abs/2205.14135
- Ouyang et al., 2022. Training language models to follow instructions with human feedback (InstructGPT, RLHF). https://arxiv.org/abs/2203.02155
- Rafailov et al., 2023. Direct Preference Optimization. https://arxiv.org/abs/2305.18290
- Qwen Team, 2024. Qwen2.5 Technical Report. https://arxiv.org/abs/2412.15115
- Liu et al., 2023. Lost in the Middle: How Language Models Use Long Contexts. https://arxiv.org/abs/2307.03172
- Lewis et al., 2020. Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks. https://arxiv.org/abs/2005.11401
- Reimers, Gurevych, 2019. Sentence-BERT. https://arxiv.org/abs/1908.10084
- Malkov, Yashunin, 2016. Efficient and robust approximate nearest neighbor search using HNSW graphs. https://arxiv.org/abs/1603.09320
- Cormack, Clarke, Büttcher, 2009. Reciprocal Rank Fusion outperforms Condorcet and individual rank learning methods. https://plg.uwaterloo.ca/~gvcormac/cormacksigir09-rrf.pdf

## Papers (Phase 5: Chapters 9–10)

- Yao et al., 2022. ReAct: Synergizing Reasoning and Acting in Language Models. https://arxiv.org/abs/2210.03629
- Malewicz et al., 2010. Pregel: A System for Large-Scale Graph Processing (the super-step model LangGraph's runtime follows). https://doi.org/10.1145/1807167.1807184
