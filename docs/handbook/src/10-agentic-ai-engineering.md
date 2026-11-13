# 10. Agentic AI Engineering

> **Chapter status: not yet written.** The evidence for this chapter comes from **Phase 5**,
> which has not started. Following the handbook's rule, nothing here is invented ahead of
> the implementation. This page records what exists today and what the chapter will contain.

## What exists today

The *control* side that bounds the agent is partly in place: the role → permission matrix
(**Implemented · Tested**), the four-eyes CHECK constraint on approvals, the append-only audit log
and the uniqueness constraints that make duplicate effects impossible (**Implemented · Tested**,
Chapter 4). The agent itself (understanding, constrained choice, explanation) and the executor
that gates its proposals are Planned. The design principle (ADR-0005, bounded action space): code
computes the eligible actions; the model may only choose among them; every proposal passes the
same checks as a human request, and executes with the invoking human's permissions, never more.

## What this chapter will cover

- Chatbots vs conventional automation vs AI agents
- Agent architecture; the ReAct pattern; planning and execution; tool selection and calling
- Memory and state; reflection and verification
- Single-agent vs multi-agent architectures, and why three departments do not need three autonomous agents (to be evaluated, not asserted)
- Human approval and bounded autonomy; agent failure recovery
- Why uncontrolled autonomy is dangerous: excessive agency, confused deputy, runaway loops
- How FlowOps makes decisions and how it prevents the LLM from performing unauthorized business operations, traced through code and tests

Each concept will follow the teaching sequence of the specification: definition → why it
exists → internal mechanism → data flow → mathematics where useful → example → how FlowOps
uses it → common mistakes → failure scenarios and debugging → trade-offs → interview
questions.
