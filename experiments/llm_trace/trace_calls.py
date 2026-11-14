"""Trace real LLM calls end to end and show the ``llm_calls`` rows they produce (handbook §6.10).

Three calls against the local model (``qwen2.5:3b`` via Ollama):

A. ``understand`` on a Hinglish request: the normal path.
B. ``understand`` with a garbage reply injected on attempt 1 (``FaultInjectingClient``), so the
   real model answers the *repair* turn: invalid_output row, then ok row.
C. ``disambiguate`` between two candidate invoices: the sent schema carries an ``enum`` of the
   offered ids.

The rows are written with :func:`app.llm.recorder.persist_calls` in a transaction on the dev
database, read back exactly as PostgreSQL stored them, then **rolled back**: the dev database is
left unchanged. Run:  make exp-trace   (needs make db-up and make llm-up)
"""

import json
import os
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from app.agents.schemas import Choice
from app.agents.tasks import Candidate, _request, disambiguate, understand
from app.database.session import get_engine, make_session_factory
from app.llm.openai_compat import OpenAICompatibleClient
from app.llm.recorder import persist_calls
from app.llm.schema import with_choice_enum
from app.llm.scripted import FaultInjectingClient
from app.models import LlmCall
from app.models.enums import LlmPurpose

HERE = Path(__file__).resolve().parent
OLLAMA = os.environ.get("OLLAMA_HOST_URL", "http://127.0.0.1:11434")
MODEL = os.environ.get("FLOWOPS_DEV_CHAT_MODEL", "qwen2.5:3b")

COLUMNS = ["id", "purpose", "prompt_version", "attempt", "status", "input_tokens",
           "output_tokens", "latency_ms", "cost_usd", "request_hash", "error_detail",
           "output_json"]


def row_table(rows: list[LlmCall]) -> list[str]:
    out = ["| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    for r in rows:
        cells = []
        for c in COLUMNS:
            v = getattr(r, c)
            if c == "request_hash":
                v = f"{v[:12]}…"
            elif c == "output_json" and v is not None:
                v = json.dumps({k: x for k, x in v.items() if x not in ([], None, False)},
                               ensure_ascii=False)
            cells.append("" if v is None else f"`{v}`".replace("|", "/"))
        out.append("| " + " | ".join(cells) + " |")
    return out


def main() -> None:
    client = OpenAICompatibleClient(base_url=f"{OLLAMA}/v1", model=MODEL, timeout=120)
    lines = ["# LLM call trace: measured", "",
             f"_Generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC by "
             f"`experiments/llm_trace/trace_calls.py`; model `{MODEL}` via Ollama, local. "
             "Rows were read back from PostgreSQL, then the transaction was rolled back._", ""]

    text_a = "Bhai ORD-1005 ka scanner toot gaya, replacement chahiye jaldi"
    a = understand(client, text_a, local_model=True)

    text_b = "Customer wants a refund on INV-1001"
    b = understand(FaultInjectingClient(client, ["garbage"]), text_b, local_model=True)

    text_c = "The payment of 14,160 last week was for the printer invoice, not the licences"
    candidates = [Candidate("INV-1001", {"items": "thermal receipt printer", "total": "14160.00",
                                         "status": "issued"}),
                  Candidate("INV-1002", {"items": "POS software licences x5",
                                         "total": "14160.00", "status": "issued"})]
    c = disambiguate(client, text_c, candidates, local_model=True)

    sent = with_choice_enum(Choice.model_json_schema(), "choice_id", ["INV-1001", "INV-1002"])
    body = client.build_body(_request("disambiguate", LlmPurpose.DISAMBIGUATE, "(system prompt)",
                                      "(fenced request)", Choice, 200, sent))

    engine = get_engine("app")
    session = make_session_factory(engine)()
    try:
        for result in (a, b, c):
            persist_calls(session, result.calls, run_id=None)
        rows = list(session.scalars(select(LlmCall).order_by(LlmCall.id.desc()).limit(
            len(a.calls) + len(b.calls) + len(c.calls))))[::-1]
        it = iter(rows)
        for label, text, result, title in (
                ("A", text_a, a, "understand, normal path"),
                ("B", text_b, b,
                 "understand, garbage injected on attempt 1, repaired by the model"),
                ("C", text_c, c, "disambiguate between two invoices")):
            mine = [next(it) for _ in result.calls]
            lines += [f"## {label}. {title}", "", f"Request: `{text}`", "",
                      f"Source of the final answer: **{result.source}**"
                      + (f"; failure `{result.llm_failure}`" if result.llm_failure else ""), ""]
            if label in "AB":
                p = result.parsed
                lines.append(f"Parsed: intent `{p.intent}`, orders {list(p.order_numbers)}, "
                             f"invoices {list(p.invoice_numbers)}, preference `{p.preference}`, "
                             f"category `{p.category}`.")
            else:
                lines.append(f"Chosen: `{result.chosen}`; reason: {result.reason}")
            lines += ["", *row_table(mine), ""]
        lines += ["## Request body sent for C (messages abridged)", "", "```json",
                  json.dumps({**body, "messages": "[system, user]"}, indent=2,
                             ensure_ascii=False), "```", ""]
    finally:
        session.rollback()
        session.close()
    (HERE / "results.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
