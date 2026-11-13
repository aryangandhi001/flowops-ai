# 15. Frontend Engineering

> **Chapter status: not yet written.** The evidence for this chapter comes from **Phase 8**,
> which has not started. Following the handbook's rule, nothing here is invented ahead of
> the implementation. This page records what exists today and what the chapter will contain.

## What exists today

No frontend code exists. The plan (`08` Phase 8): React + TypeScript built with Vite, TanStack
Query for server state, React Router, API types generated from the backend's OpenAPI schema, no
hard-coded sample data (every view reads the API), model-generated text rendered as text only.

## What this chapter will cover

- Frontend architecture, React and TypeScript, component structure
- API integration with generated types; state management (server state vs UI state)
- Workflow visualization (run timeline: steps, tools, policies, approvals, verified result)
- Approval queue, audit viewer with chain verification, benchmark dashboard, escalations
- Error and loading states
- Screenshots from the actual application

Each concept will follow the teaching sequence of the specification: definition → why it
exists → internal mechanism → data flow → mathematics where useful → example → how FlowOps
uses it → common mistakes → failure scenarios and debugging → trade-offs → interview
questions.
