# 9. LangGraph

> **Chapter status.** Written for Phase 5. Config C runs on LangGraph **1.2.22** with
> `langgraph-checkpoint-postgres` **3.2.1** (`pyproject.toml`). The graph, checkpointer, interrupt
> and resume are **Implemented · Tested**: `backend/tests/test_config_c.py` (25 tests, including
> one per conditional edge, a process restart and the failure matrix) and
> `backend/tests/test_bypass.py`. **Live run (2026-11-15):** the graph ran end to end on the local
> `qwen2.5:3b` (`backend/tests/test_live_workflows.py`, three runs, all as expected; Chapter 10
> §10.13). **Not yet done:** any benchmark numbers (Phase 6). Subgraphs are explained as a concept;
> FlowOps does not use them.

## 9.1 What LangGraph is, and why FlowOps uses it

**Definition.** LangGraph is a library for building programs as a **graph of steps over a shared
state**. You declare a state type, write each step as a plain function (a *node*) that reads the
state and returns changes, connect the nodes with *edges* (fixed or conditional), and compile.
The compiled graph runs the nodes, merges their changes into the state, and can save the state
after every step (a *checkpoint*) so a run can pause and continue later, even in another process.

**Why it exists.** An LLM application that does more than one call needs control flow: "if the
model could not understand, ask the user; if two orders match, choose; if the amount is too high,
wait for a human." Written as ordinary code, that control flow gets tangled with retries,
persistence and pausing. LangGraph separates three things: *what each step does* (nodes), *what
happens next* (edges), and *how a run survives time and crashes* (checkpoints).

**How it works inside (the execution model).** LangGraph executes in **super-steps**, a model
borrowed from Google's Pregel system for graph processing. In each super-step, every node that is
due runs; each returns a partial state update; the updates are merged into the state through the
state's *reducers*; the checkpointer saves the new state; then the edges decide which nodes run in
the next super-step. FlowOps' graph is a single path (one node per super-step), so in practice a
super-step is "one node ran".

**Why FlowOps uses it (ADR-0003).** For three things it does well and that would be work to
write by hand: explicit conditional edges, an append-only state with reducers, and a **durable
pause** at the approval step that survives a process restart. Just as important is what it does
*not* do in FlowOps: **no business logic lives in LangGraph.** The playbooks, the policy engine
and the ToolExecutor do not import it. If LangGraph were removed, Config A (Chapter 11) would
still run the same playbooks.

## 9.2 StateGraph and state

**Definition.** A `StateGraph` is built from a **state schema**: a type describing every value a
run carries between nodes. Nodes receive the current state and return a dict of the keys they
change.

**FlowOps' state** (`backend/app/workflows/config_c/state.py`, excerpt):

```python
class RunState(TypedDict, total=False):
    run_id: str
    text: str
    route: str                                   # the condition the next edge reads
    understanding: dict[str, Any]                # Parsed, JSON form
    understood_by: str                           # "llm" | "fallback"
    llm_calls: int                               # provider calls so far (run budget)
    context: dict[str, Any]                      # customer, candidates, chosen order
    plan: dict[str, Any]                         # intent, remedy, eligible, default, chosen_by
    removed: list[str]                           # remedies removed after a policy denial
    replans: int
    outcome: dict[str, Any]                      # Outcome, JSON form
    pending: dict[str, Any] | None               # approval_request_id + resume data
    approval_status: str | None
    executions: Annotated[list[dict[str, Any]], operator.add]
    errors: Annotated[list[dict[str, Any]], operator.add]
```

**The rule: the state is resumption data, not the source of truth.** It holds identifiers and
small facts as plain JSON values (strings, numbers, lists, dicts): `"ORD-1001"`, never an `Order`
object. Every node re-reads the records it acts on from the database. Three reasons:

1. A checkpoint is written by one process and may be read by another hours later; an ORM object
   cannot travel that way, and its data would be stale anyway.
2. If the state and the database disagree, the database wins. An approval, for example, is
   always re-read from `approval_requests`, never trusted from the state (§9.9).
3. A human can inspect a checkpoint and understand it.

**Runtime context is separate from state.** Things a node needs but that must never be saved (the
database session, the executor, the clock, the LLM client) travel in a `Deps` object passed as
LangGraph's *runtime context* (`StateGraph(RunState, context_schema=Deps)`, and
`graph.invoke(..., context=deps)`). Context is supplied fresh on every invocation and never
checkpointed.

## 9.3 Reducers

**Definition.** A reducer is the function that merges a node's returned value for a key into the
existing value. The default reducer is *replace*: the new value overwrites the old. A key
annotated with a different function uses that function instead.

**Mechanism.** For `executions: Annotated[list[...], operator.add]`, if the state holds
`[a, b]` and a node returns `{"executions": [c]}`, the new state is `operator.add([a, b], [c]) =
[a, b, c]`.

**How FlowOps uses it.** `executions` (every tool call's outcome) and `errors` are append-only:
a node returns only its *new* entries. No node can overwrite another node's history by accident.
Every other key uses replace, because those keys describe the current situation (`route`, `plan`,
`outcome`).

**Common mistake.** Returning the whole list from a node whose key has an `operator.add`
reducer duplicates every entry. Return only the new items.

## 9.4 Nodes

**Definition.** A node is a function `(state, runtime) -> dict` registered with
`builder.add_node(name, fn)`. LangGraph inspects the function's signature to decide what to
pass: a parameter named **`runtime`** receives the `Runtime` object whose `.context` is the
`Deps`.

**FlowOps' node contract** (module docstring of `config_c/nodes.py`): each node loads the run,
does **one** job, records one `workflow_steps` row with observable facts, and returns only the
keys it changes, including `route`, the value the next edge reads. A node never decides
permissions or policy. Every write is a ToolExecutor call made as the human who submitted the
request, through the same playbook code Config A uses.

**Nodes must be re-entrant.** LangGraph re-runs a node *from its start* when a run resumes after
an interrupt or after a retry. So a node must never assume it runs once:
- writes go through the executor with an operation key (`plan_step`), so a repeated call is a
  replay, not a second write (Chapter 4 §4.8);
- run-status changes check the current status first. In `await_approval`:
  `if rec.run.status == RunStatus.RUNNING: rec.finish(RunStatus.AWAITING_APPROVAL, ...)`.

**The 15 nodes.** `validate_input`, `understand`, `resolve_context`, `disambiguate`, `plan`,
`check_policy`, `execute`, `await_approval`, `verify`, `finalize`, and five terminal nodes:
`clarify`, `escalate`, `reject`, `cancel`, `fail`. The LLM is used in exactly three:
`understand`, `disambiguate` (choose among listed orders) and `plan` (choose among eligible
remedies), plus the explanation written in `finalize`. Each has a deterministic fallback.

## 9.5 Edges and conditional edges: one table

**Definition.** A fixed edge (`add_edge(a, b)`) always goes from `a` to `b`. A conditional edge
(`add_conditional_edges(a, router, path_map)`) calls `router(state)` after `a` runs and follows
the edge named by its return value.

**FlowOps builds all conditional edges from one table** (`config_c/graph.py`):

```python
EDGES: dict[str, dict[str, str]] = {
    "validate_input": {"understand": "understand", "reject": "reject"},
    "understand": {"resolve_context": "resolve_context", "clarify": "clarify",
                   "escalate": "escalate"},
    "resolve_context": {"plan": "plan", "disambiguate": "disambiguate", "clarify": "clarify"},
    "disambiguate": {"plan": "plan", "escalate": "escalate"},
    "plan": {"check_policy": "check_policy"},
    "check_policy": {"execute": "execute", "plan": "plan", "reject": "reject"},
    "execute": {"verify": "verify", "await_approval": "await_approval", "escalate": "escalate",
                "reject": "reject", "cancel": "cancel", "clarify": "clarify", "fail": "fail"},
    "await_approval": {"execute": "execute", "await_approval": "await_approval"},
    "verify": {"finalize": "finalize", "fail": "fail"},
}
```

The router is trivial: it returns `state["route"]`, which the node just set. The *decision* is
made inside the node, in testable Python; the edge only follows it. `build_graph()` loops over
`EDGES` to call `add_conditional_edges`, and the terminals get fixed edges to `END`.

**Why one table.** The same table drives the drawing in this chapter, the code, and a test:
`test_scenarios_cover_every_conditional_edge` computes every `(node, route)` pair from `EDGES`
and fails if any pair is not taken by at least one scenario. A new edge without a test fails the
suite, so the picture, the code and the tests cannot drift apart.

## 9.6 Cycles, bounded loops and the recursion limit

**Definition.** A cyclic graph has an edge back to an earlier node. Cycles are how an agent
"tries again". Unbounded, they are how an agent loops forever and burns money.

**FlowOps has exactly two cycles, both bounded by code:**

| Cycle | Bound |
|---|---|
| `check_policy → plan → check_policy` (replan without the denied remedy) | at most **one** replan (`replans < 1`), and only if another eligible remedy remains |
| `await_approval → await_approval` (resumed while the approval is still pending) | one iteration per resume call; each pauses again immediately |

**The backstop.** `RECURSION_LIMIT = 25` super-steps per invocation (`05` §6). The longest
legitimate path is 10 steps in the first invocation (validate, understand, resolve_context,
disambiguate, plan, check_policy, plan, check_policy, execute, await_approval) and 4 after resume
(await_approval, execute, verify, finalize). If the limit is ever hit, LangGraph raises
`GraphRecursionError`; the driver marks the run `failed` with `RETRY_EXHAUSTED`. Hitting it means
a bug, never a normal outcome.

**Budget beyond steps.** `LLM_CALLS_PER_RUN = 6`: once a run has made six provider calls, every
LLM task takes its deterministic fallback. Steps bound time; this bounds cost.

## 9.7 The FlowOps graph, executed step by step

```mermaid
flowchart TD
  S((start)) --> V[validate_input]
  V -- understand --> U[understand]
  V -- reject --> RJ[reject]
  U -- resolve_context --> RC[resolve_context]
  U -- clarify --> CL[clarify]
  U -- escalate --> ES[escalate]
  RC -- plan --> P[plan]
  RC -- disambiguate --> D[disambiguate]
  RC -- clarify --> CL
  D -- plan --> P
  D -- escalate --> ES
  P --> CP[check_policy]
  CP -- execute --> EX[execute]
  CP -- "plan (one replan)" --> P
  CP -- reject --> RJ
  EX -- verify --> VE[verify]
  EX -- await_approval --> AA[await_approval]
  EX -- "escalate / reject / cancel / clarify / fail" --> T[terminal nodes]
  AA -- "execute (decided)" --> EX
  AA -- "await_approval (still pending)" --> AA
  VE -- finalize --> F[finalize]
  VE -- fail --> FL[fail]
```

*Figure 9.1 — The Config C graph as built from `graph.EDGES`. LLM-assisted nodes: `understand`,
`disambiguate`, `plan`, and the explanation in `finalize`. Every write happens in `execute`,
through the ToolExecutor.*

**One run, traced** (the Chapter 1 §1.8 scenario, seed data; `test_scenario[refund_after_approval_across_restart]`).
Request from a support agent: *"ABC Technologies says one scanner kit on ORD-1001 arrived
cracked. They want their money back, not a replacement."*

1. **`ConfigC.submit`** creates the `workflow_runs` row (`received`) and invokes the graph with
   `thread_id = str(run_id)` and the initial state (`run_id`, `text`, counters at 0).
2. **`validate_input`**: not empty, ≤ the length limit, the actor is active. Moves the run to
   `running`. Route `understand`.
3. **`understand`**: the LLM task returns structured fields, validated and grounded (Chapter 6):
   order `ORD-1001`, category `damaged_item`, preference `refund`, rejected `replacement`. Its
   `llm_calls` rows are written against the run. Route `resolve_context`.
4. **`resolve_context`**: code finds customer `CUST-1001` and exactly one candidate order. Route
   `plan` (two candidates would route to `disambiguate`).
5. **`plan`**: the playbook says both `refund` and `replacement` are eligible (physical item,
   delivered 12 days ago). With two eligible options, the LLM chooses between them
   (`select_option`); it picks `refund`. Route `check_policy`.
6. **`check_policy`**: an advisory pre-check, the return window only: 12 days ≤ 30. Route
   `execute`. (The executor runs the full policy again at write time, whatever this says.)
7. **`execute`**: the playbook calls `create_ticket`, `request_refund` (₹14,160, computed by code)
   and `process_refund`. The executor's policy engine sees ₹14,160 > ₹10,000 and returns
   `approval_required` with a new approval request bound to this exact payload. Route
   `await_approval`; `pending` holds the approval id.
8. **`await_approval`**: moves the run to `awaiting_approval` and calls `interrupt(...)`. The
   checkpoint is saved and `invoke` returns. The HTTP request answers 201 with
   `status: awaiting_approval`. **No process holds this run in memory any more.**
9. *Later, possibly after a restart:* a finance manager approves through
   `POST /approvals/{id}/decision`, which checks role, four-eyes and expiry, then calls
   `ConfigC.resume`. A **new** graph instance loads the checkpoint for that `thread_id`.
10. **`await_approval` re-runs from the start**: `interrupt()` now returns the resume value,
    which is ignored for authority; the node re-reads the approval row: `approved`. Moves the run
    back to `running`. Route `execute`.
11. **`execute`** again, now on the resume path: `resume_after_approval` calls `process_refund`
    once more. The executor finds the approved, unused approval with the same payload hash,
    consumes it, and processes the refund (payout keyed `payout:RF-…`). Route `verify`.
12. **`verify`**: fresh queries after commit check the combination the outcome claims: refund
    `processed`, ticket resolved as a refund, the two linked (`workflows/verify.py`). Route
    `finalize`.
13. **`finalize`**: writes the explanation (LLM with fact check, or a template) and marks the run
    `completed`.

The test runs exactly this, with a scripted model and a **new `ConfigC` instance for the resume**
to stand in for a restarted process.

## 9.8 Checkpointing and persistence

**Definition.** A checkpointer saves the graph's state after every super-step, keyed by a
**thread id**. Invoking the graph again with the same thread id continues from the latest
checkpoint.

**FlowOps' setup** (`config_c/checkpoint.py`, migration `0002_langgraph_schema.py`):

- `PostgresSaver` on a small `psycopg` connection pool (autocommit, dict rows, no prepared
  statements), as the **application** role.
- Its four tables (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`,
  `checkpoint_migrations`) live in their own schema, **`langgraph`**, apart from the business
  tables in `public`. The migration creates the schema and grants the app role
  `SELECT, INSERT, UPDATE` but **not `DELETE`**, like every other table: an old checkpoint is
  evidence of how a run paused and resumed.
- The tables are created by LangGraph's own versioned setup (`PostgresSaver.setup()`), run as the
  owner role (`make migrate`), because their layout belongs to the library version.
- **thread id = run id.** One run, one thread (`test_thread_id_is_the_run_id`).
- **`durability="sync"`**: each checkpoint is written before the next step starts. The
  alternatives, `"async"` (write while the next step runs) and `"exit"` (write only when the
  invocation ends), are faster but can lose the last completed step on a crash.

**What a checkpoint contains:** the values of every state key (as blobs), the pending writes of
the current step, which nodes run next, any pending interrupt, and a link to the parent
checkpoint. It does **not** contain the `Deps` context.

**Security: a strict serializer.** LangGraph's default serializer can rebuild arbitrary Python
types named in the checkpoint data by importing and calling them. Anyone able to write to the
checkpoint tables could then execute code in the application. FlowOps passes
`JsonPlusSerializer(allowed_msgpack_modules=None)` (`checkpoint.strict_serde()`), which rebuilds
only LangGraph's built-in safe types. This is possible because the state holds only JSON-like
values. An autouse test fixture fails any test in which the serializer warns about an unexpected
type. (The negative control is in §9.15.)

## 9.9 Interrupts and human-in-the-loop

**Definition.** `interrupt(value)` called inside a node pauses the run: LangGraph saves a
checkpoint with the interrupt pending and `invoke` returns, with the interrupt's value under
`__interrupt__`. To continue, the caller invokes the graph with `Command(resume=v)` on the same
thread. **The interrupted node then runs again from its first line**, and this time
`interrupt()` returns `v` instead of pausing.

**FlowOps' `await_approval`** (excerpt, `config_c/nodes.py`):

```python
def await_approval(state: RunState, runtime: Rt) -> dict[str, Any]:
    """Pause until a human decides. The value passed on resume is ignored for authority: the
    decision is re-read from ``approval_requests`` (bypass attempt #9)."""
    rec = _rec(state, runtime)
    pending = state["pending"]
    if rec.run.status == RunStatus.RUNNING:
        outcome = outcome_from_json(state["outcome"])
        rec.finish(RunStatus.AWAITING_APPROVAL, outcome=outcome.as_dict(), ...)
    interrupt({"approval_request_id": pending["approval_request_id"]})
    approval = rec.session.get(ApprovalRequest, uuid.UUID(pending["approval_request_id"]),
                               populate_existing=True)
    status = approval.status if approval is not None else ApprovalStatus.CANCELLED
    if status == ApprovalStatus.PENDING:
        return {"route": "await_approval"}
    ...
    return {"approval_status": str(status), "route": "execute"}
```

**The resume value carries no authority.** Whoever calls resume might pass
`{"approved": True}`. The node ignores it and reads the approval row, which only the approval
endpoint can change (after role, four-eyes and expiry checks). And even then, the executor
re-checks the approval's payload hash before acting.
`test_pause_survives_a_restart_and_resume_carries_no_authority` resumes with a forged payload on a
fresh graph instance while the approval is pending: nothing happens.

**Human-in-the-loop, in general,** means a person must act before the run can continue. LangGraph
supplies the pause. The *meaning* of the human's action (who may decide, on what exactly, and
until when) has to come from the application: here, approval rows bound to a payload hash
(Chapter 14 §14.4).

## 9.10 Resume and recovery

FlowOps' driver (`config_c/driver.py`) has three entry points:

| Method | When | What it does |
|---|---|---|
| `submit` | a new request | creates the run, invokes with the initial state |
| `resume` | an approval was decided | if the run is `awaiting_approval` and its approval is no longer pending, invokes with `Command(resume=...)`; otherwise returns without running anything |
| `recover` | a process died mid-run | if the run is still `received`/`running`, invokes with `None`: LangGraph continues from the last checkpoint and re-runs the interrupted node |

**Recovery is safe because of the executor, not because of LangGraph.** When `recover` re-runs a
node that had already written something, the executor finds a succeeded execution under the same
operation key and returns the stored result (`test_crash_between_request_and_process_resumes_from_the_checkpoint`:
the refund request exists once).

**A bug found here.** The driver first sent `Command(resume=value or {})`. In LangGraph 1.2.22 a
falsy resume value such as `{}` is treated as **no resume**: the graph stays interrupted and
nothing happens. A ten-line standalone graph confirmed it (`{}` stays paused, `{"x": 1}`
resumes). The driver now always sends a non-empty value.

## 9.11 Retry handling

LangGraph can retry a node that raises: `add_node(..., retry_policy=RetryPolicy(...))`, with
exponential backoff and jitter. FlowOps uses it for one node and one failure:

```python
# A lost database connection inside ``execute`` is retried: the executor's operation keys make
# a repeated call a replay, never a second write (01 §8.4 "DB connection lost mid-transaction").
EXECUTE_RETRY = RetryPolicy(max_attempts=3, initial_interval=0.2, retry_on=OperationalError)
```

**Why only there.** Retrying a node is only safe if repeating it has no extra effect. `execute`
qualifies because of operation keys (`test_lost_db_connection_in_execute_is_retried_without_duplicates`).
LLM failures are *not* retried at the graph level: `call_structured()` already retries transient
errors and repairs invalid output once (Chapter 6 §6.5), and retrying again at node level would
multiply calls and cost. Retrying a node that sends an email or calls a non-idempotent API would
repeat the side effect.

## 9.12 Subgraphs (concept; not used in FlowOps)

**Definition.** A subgraph is a compiled graph used as a node of another graph. It has its own
state (or shares keys with the parent) and can have its own checkpoints and interrupts.

**When it helps.** A large system with independent teams of nodes (for example a "research"
subgraph and a "writing" subgraph), reuse of one flow in several graphs, or multi-agent setups in
which each agent is a graph.

**Why FlowOps does not use it.** One graph of 15 nodes, with all department logic in the
playbooks, is small enough to read in one picture. Subgraphs would add a second state boundary to
reason about, and more checkpoint namespaces, for no gain. The playbook functions already play
the role of reusable sub-flows.

## 9.13 Configs A, B and C compared

| | Config A (Chapter 11) | Config B | Config C |
|---|---|---|---|
| Who understands the request | rule parser | the LLM, free-form | the LLM, validated, rule fallback |
| Who decides what happens next | Python control flow | the LLM picks any tool, any order | code; the LLM chooses only among eligible options |
| Control flow | hand-written driver | a loop of up to 10 turns | LangGraph graph from `EDGES` |
| Executor | full | **reduced**: no policy, approval, replay or verification | full |
| Pause for approval | yes (run row + resume) | no approvals at all | yes (`interrupt` + checkpoint) |
| Code | `workflows/config_a/` | `workflows/config_b/` | `workflows/config_c/` |
| Tests | `test_config_a.py` | `test_config_b.py` | `test_config_c.py`, `test_bypass.py` |

**Config B is the baseline the benchmark compares C against**: the same model, tools and
structured-output machinery, the policy values in its prompt, but no control layer. Two tests
document what that means: `test_no_approval_gate_a_large_refund_is_processed_directly` (₹14,160
processed with no approval request) and
`test_no_idempotent_replay_the_same_call_twice_writes_twice`. These are not bugs to fix in B; they
are what FlowOps-Bench (Phase 6) measures. Chapter 10 discusses B as an agent.

## 9.14 Testing the graph

- **Scenario table** (`test_config_c.py::SCENARIOS`, 14 scenarios): each names a play, the
  expected final status, and the edges it must take. Examples: `model_picks_among_orders`,
  `policy_denies_twice` (replan, then reject), `approval_expired`, `payout_fails`,
  `forged_resume_while_pending`.
- **Edge coverage**: `test_scenarios_cover_every_conditional_edge` (§9.5).
- **Restart**: every resume in the tests uses a new `ConfigC` instance.
- **Failure matrix** (`01` §8.4): timeout, invalid output twice, lost DB connection, crash between
  two writes, payout failure, verification mismatch, approval rejected; each has a test.
- **Same behaviour without a model**: `test_without_a_model_config_c_behaves_like_config_a`.
- **Scripted model**: every LLM reply is scripted (`ScriptedClient`), so the tests are
  deterministic and need no GPU. Live runs are separate (`make test-live`).
- **Live smoke run** (`test_live_workflows.py`, `-m live_llm`): the refund and the replacement on
  `qwen2.5:3b`, in a rolled-back transaction. The refund paused at `process_refund`
  (`approval_required`: ₹14,160 above the ₹10,000 limit), resumed in a new `ConfigC` instance
  after a finance manager's approval, then paid, verified and finalised. The only hard assertion
  that does not depend on the model's accuracy: nothing is paid before a decision.

## 9.15 Common mistakes, debugging, and the bugs this project hit

**Mistakes (each one happened here or was designed against):**
- *Naming the runtime parameter anything but `runtime`.* LangGraph injects by name. The nodes
  were first written with `rt` and every node failed with "missing 1 required positional argument".
- *Resuming with an empty value* (§9.10).
- *Putting rich objects in state.* An enum (`ToolExecutionStatus`) reached the checkpoint; LangGraph
  warned that it will refuse such types. State now holds `str(status)`.
- *Treating the checkpoint as truth.* Re-read the database in every node.
- *Non-re-entrant nodes.* Any write before an `interrupt()` in the same node runs again on resume.
- *Retrying non-idempotent nodes* (§9.11).

**Debugging checklist.**
1. `GET /api/v1/workflow-runs/{id}` shows every `workflow_steps` row with inputs and outputs; the
   last step tells you where a run stopped.
2. `SELECT checkpoint_id, metadata FROM langgraph.checkpoints WHERE thread_id = '<run id>' ORDER
   BY checkpoint_id;` shows how far the graph got.
3. Run status and graph position disagree? The status is authoritative; `recover` re-runs from
   the last checkpoint.

**A test that did not test.** The first version of the serializer guard fixture read
`caplog.records` after `yield`, which holds only the *teardown* phase's records, so it passed even
with the enum put back. The negative control (re-introduce the enum, expect a failure) caught it;
the fixture now reads `caplog.get_records("call")`. Lesson: a new guard is not done until you have
seen it fail.

## 9.16 Interview questions for this chapter

1. *What does a checkpoint contain, and why is it not the source of truth?* State values, pending
   writes, next nodes, pending interrupts, parent link. It can be stale and is written by the
   graph, not by the business transaction; every node re-reads the database, and approvals are
   re-read from their table.
2. *What happens to code before `interrupt()` when a run resumes?* It runs again, because the node
   restarts from its first line. Make it idempotent or guard it.
3. *How does FlowOps stop a forged resume from approving a refund?* The resume value is ignored;
   the node reads the approval row, and the executor re-checks its payload hash.
4. *Why build edges from a table?* One source for code, drawing and an edge-coverage test.
5. *Why is the recursion limit 25 when the longest path is 10?* It is a backstop for bugs, not a
   flow-control mechanism; real loops are bounded in code.
6. *Why retry only `execute` at node level?* It is the only node whose repetition is guaranteed
   harmless (operation keys); LLM retries already happen inside `call_structured()`.
7. *What is the security risk in LangGraph's default checkpoint serializer?* It can import and call
   types named in checkpoint data; write access to those tables becomes code execution. FlowOps
   uses the strict allowlist.
8. *Config B processed a ₹14,160 refund with no approval. Is that a bug?* No: B is the ablation
   baseline without a control layer; the benchmark measures exactly that difference.
9. *Draw the graph and name the condition on every edge.* Figure 9.1; the conditions are the
   `route` values in `EDGES`.
