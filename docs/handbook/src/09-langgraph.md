# 9. LangGraph

> **Chapter status: not yet written.** The evidence for this chapter comes from **Phase 5 (orchestration)**,
> which has not started. Following the handbook's rule, nothing here is invented ahead of
> the implementation. This page records what exists today and what the chapter will contain.

## What exists today

LangGraph is chosen for the Config C graph (ADR-0003) but not yet installed. The graph is fully
designed (`03` §2, Figure 2.4 in Chapter 2): nodes, edges, conditions, state schema, interrupt at
`await_approval`, PostgreSQL checkpointer, recursion limit 25. The Alembic environment already
excludes LangGraph's checkpoint tables (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`,
`checkpoint_migrations`) so the library can own them. Key principle, fixed in advance: **the
checkpoint is resumption state, not the source of truth**; the executor re-reads approvals and
re-runs every guard on resume.

## What this chapter will cover

- StateGraph, state schemas and reducers; nodes, edges, conditional edges; compilation
- Cycles and bounded retry/replan loops; recursion limits
- Checkpointing and persistence with the PostgreSQL checkpointer
- Interrupts, human-in-the-loop, resume and recovery, including across a process restart
- Subgraphs, retry handling, tracing
- The actual FlowOps graph executed step by step, every node, edge and failure path
- Comparison: hand-written state machine (Config A) vs basic tool loop (Config B) vs LangGraph (Config C)

Each concept will follow the teaching sequence of the specification: definition → why it
exists → internal mechanism → data flow → mathematics where useful → example → how FlowOps
uses it → common mistakes → failure scenarios and debugging → trade-offs → interview
questions.
