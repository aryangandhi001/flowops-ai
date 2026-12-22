"""What a hosted model may see (threat T12), and proof that a local model sees what it always did.

* Hosted: every message is masked at the last point before the network, the reply gets the real
  values back before validation, and nothing remembers the map.
* Local: the bytes on the wire equal hashes recorded from commit 0b2a690, before masking existed.
  The published benchmark numbers were measured on those prompts.
"""

import ast
import hashlib
import json
import logging
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, ClassVar, get_args

import pytest
from c_harness import EXPLAINED, understanding
from c_harness import Harness as HarnessC
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_config_b import Harness as HarnessB
from test_config_b import call, finish

import app
from app.agents.prompt_loader import fence_untrusted, load_prompt
from app.agents.tasks import Candidate, Option, disambiguate, explain, select_option, understand
from app.core.config import REPO_ROOT, Settings
from app.llm import client_from_settings
from app.llm.base import LlmClient, LlmRequest, LlmTimeout, Message
from app.llm.masking import MaskingClient
from app.llm.openai_compat import OpenAICompatibleClient
from app.llm.scripted import ScriptedClient
from app.models import Contact, LlmCall
from app.models.enums import LlmPurpose, RunStatus

FAST: dict[str, Any] = {"sleep": lambda _s: None}
TEXT = ("Kaveri Textiles wants 30 FS-STD seats. Contact ravi.kumar@kaveritextiles.example or "
        "+91 98765 43210, order ref 9876543211.")
EMAIL, PHONE = "ravi.kumar@kaveritextiles.example", "+91 98765 43210"
LEAD = {"intent": "sales.new_lead", "company_name": "Kaveri Textiles", "quantity": 30,
        "product_skus": ["FS-STD"], "contact_email": "[EMAIL_1]"}


def sent(client: ScriptedClient, call: int = 0) -> str:
    return "\n".join(m.content for m in client.requests[call].messages)


def request(*messages: tuple[str, str]) -> LlmRequest:
    return LlmRequest(purpose=LlmPurpose.UNDERSTAND, prompt_version="t-v1",
                      messages=tuple(Message(role, text) for role, text in messages))  # type: ignore[arg-type]


# --- which providers are masked -------------------------------------------------------------------

@pytest.mark.parametrize(("provider", "url", "model", "local"), [
    ("openai_compatible", "http://localhost:11434/v1", "qwen2.5:3b", True),
    ("openai_compatible", "http://127.0.0.1:11434/v1", "qwen2.5:3b", True),
    ("openai_compatible", "http://[::1]:11434/v1", "qwen2.5:3b", True),
    ("openai_compatible", "https://api.example.com/v1", "m", False),
    ("openai_compatible", "https://localhost.example.com/v1", "m", False),
    ("openai_compatible", "https://api.example.com/v1?via=127.0.0.1", "m", False),
    ("openai_compatible", "http://192.168.1.20:11434/v1", "qwen2.5:3b", False),
    ("openai_compatible", "http://localhost:11434/v1", "gpt-oss:120b-cloud", False),
    ("anthropic", "http://localhost:11434/v1", "", False)])
def test_only_a_model_on_this_machine_gets_unmasked_prompts(provider: Any, url: str, model: str,
                                                            local: bool) -> None:
    settings = Settings(llm_provider=provider, llm_base_url=url, llm_model=model, llm_api_key="k")  # type: ignore[arg-type]
    assert settings.llm_is_local is local
    assert isinstance(client_from_settings(settings), MaskingClient) is not local


def test_a_new_provider_is_masked_until_someone_declares_it_local() -> None:
    providers = set(get_args(Settings.model_fields["llm_provider"].annotation))
    local = {p for p in providers
             if Settings.model_construct(llm_provider=p, llm_base_url="https://x.example",
                                         llm_model="m").llm_is_local}
    assert local == {"none", "scripted"}


def test_masking_can_be_switched_on_for_a_local_model_but_not_off_for_a_hosted_one() -> None:
    local = Settings(llm_provider="openai_compatible", llm_model="m", llm_mask_local=True,
                     llm_base_url="http://localhost:11434/v1")
    assert isinstance(client_from_settings(local), MaskingClient)
    hosted = local.model_copy(update={"llm_base_url": "https://api.example.com/v1",
                                      "llm_mask_local": False})
    assert isinstance(client_from_settings(hosted), MaskingClient)


def test_application_code_builds_adapters_in_one_place() -> None:
    """``client_from_settings`` decides about masking, so nothing else may construct an adapter."""
    root = Path(app.__file__).parent
    builders = {path.relative_to(root).as_posix() for path in root.rglob("*.py")
                for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in ("OpenAICompatibleClient", "AnthropicClient")}
    assert builders == {"llm/__init__.py"}


# --- local prompts are byte-identical -------------------------------------------------------------

class _Recorder(BaseHTTPRequestHandler):
    bodies: ClassVar[list[bytes]] = []

    def do_POST(self) -> None:
        _Recorder.bodies.append(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(400)                         # permanent: exactly one call per task
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_args: Any) -> None:
        pass


@pytest.fixture
def wire() -> Iterator[str]:
    _Recorder.bodies = []
    server = HTTPServer(("127.0.0.1", 0), _Recorder)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1"
    server.shutdown()
    server.server_close()


GOLDEN = json.loads((Path(__file__).parent / "data" / "local_prompts_golden.json")
                    .read_text(encoding="utf-8"))
TASKS: dict[str, Callable[[LlmClient | None, str], Any]] = {
    "understand": lambda c, text: understand(c, text),
    "disambiguate": lambda c, text: disambiguate(c, text, [
        Candidate("ORD-1005", {"items": ["1 x HW-SCN (Barcode scanner)"], "total": "14160.00"}),
        Candidate("ORD-1009", {"items": ["2 x HW-POS (POS terminal)"], "total": "118000.00"})]),
    "select_option": lambda c, text: select_option(c, text, [
        Option("refund", "Refund the affected item's price to the customer."),
        Option("replacement", "Send a replacement unit for the affected item.")],
        default="refund"),
    "explain": lambda c, _text: explain(c, {
        "decision": "refund", "summary": "Refund paid on INV-1004; customer phone 98765 43210",
        "contact_email": "priya.nair@abcfoods.example", "amount": "14160.00"}, template="t"),
}


@pytest.mark.parametrize("task", sorted(TASKS))
def test_local_prompts_are_the_bytes_the_benchmark_measured(wire: str, task: str) -> None:
    """A failure here means the prompts changed: the published numbers no longer describe them.
    Re-measure before recording new hashes (see the note in the golden file)."""
    client = client_from_settings(Settings(llm_provider="openai_compatible", llm_base_url=wire,
                                           llm_model="qwen2.5:3b"))
    assert type(client) is OpenAICompatibleClient
    TASKS[task](client, GOLDEN["text"])
    [body] = _Recorder.bodies
    assert {"bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()} == \
        GOLDEN["bodies"][task]


@pytest.mark.parametrize("task", sorted(TASKS))
def test_the_same_requests_reach_a_hosted_model_masked(wire: str, task: str) -> None:
    client = client_from_settings(Settings(llm_provider="openai_compatible", llm_base_url=wire,
                                           llm_model="qwen2.5:3b", llm_mask_local=True))
    TASKS[task](client, GOLDEN["text"])
    [body] = _Recorder.bodies
    seen = "\n".join(m["content"] for m in json.loads(body)["messages"])
    for personal in GOLDEN["personal"]:
        assert personal not in seen
    if task != "explain":
        for business in GOLDEN["business"]:
            assert business in seen


def test_config_b_sends_a_local_model_the_text_as_typed(db: Session) -> None:
    h = HarnessB(db)
    h.run(TEXT, finish("needs_clarification"))
    system, user = h.llm.requests[0].messages
    assert user.content == fence_untrusted(TEXT)
    assert "placeholder" not in system.content


# --- masking and restoring ------------------------------------------------------------------------

def test_understand_works_on_placeholders_and_returns_real_values() -> None:
    model = ScriptedClient([LEAD])
    r = understand(MaskingClient(model), TEXT, **FAST)
    seen = sent(model)
    assert "[EMAIL_1]" in seen and "[PHONE_1]" in seen
    assert EMAIL not in seen and "98765" not in seen.replace("9876543211", "")
    assert "order ref 9876543211" in seen and "30 FS-STD seats" in seen
    assert r.source == "llm" and len(r.calls) == 1                # no repair was needed
    assert r.parsed.contact_email == EMAIL


@pytest.mark.parametrize("written", ["[EMAIL_1]", "EMAIL_1", "[email_1]"])
def test_a_slightly_changed_placeholder_is_still_understood(written: str) -> None:
    r = understand(MaskingClient(ScriptedClient([LEAD | {"contact_email": written}])), TEXT, **FAST)
    assert len(r.calls) == 1 and r.parsed.contact_email == EMAIL


def test_an_invented_placeholder_fails_grounding_like_any_invented_value() -> None:
    model = ScriptedClient([LEAD | {"contact_email": "[EMAIL_7]"}, LEAD])
    r = understand(MaskingClient(model), TEXT, **FAST)
    assert r.calls[0].error_detail == "email [EMAIL_7] does not appear in the request"
    assert r.parsed.contact_email == EMAIL
    assert EMAIL not in sent(model, 1) and "[EMAIL_7]" in sent(model, 1)  # the repair turn, too


def test_the_repair_turn_is_masked_even_when_the_reply_was_restored() -> None:
    wrong = LEAD | {"category": "damaged_item"}                    # only for support requests
    model = ScriptedClient([wrong, LEAD])
    understand(MaskingClient(model), TEXT, **FAST)
    assistant = model.requests[1].messages[2]
    assert assistant.role == "assistant" and "[EMAIL_1]" in assistant.content
    assert EMAIL not in sent(model, 1)


def test_a_placeholder_typed_by_the_customer_is_never_exchanged_for_real_data() -> None:
    model = ScriptedClient(["[EMAIL_1] [EMAIL_2]"])
    out = MaskingClient(model).complete(request(
        ("system", "rules"), ("user", "I am [EMAIL_1]."), ("user", f"memo: {EMAIL}")))
    assert "I am [EMAIL_1]." in sent(model) and "memo: [EMAIL_2]" in sent(model)
    assert out.text == f"[EMAIL_1] {EMAIL}"


def test_equal_values_share_a_placeholder_and_numbering_is_stable_between_turns() -> None:
    model = ScriptedClient(["{}", "{}"])
    client = MaskingClient(model)
    first = (("system", "s"), ("user", f"{EMAIL}, {PHONE}, {EMAIL}"))
    client.complete(request(*first))
    client.complete(request(*first, ("assistant", f"ask {PHONE}"), ("user", "a@b.example")))
    assert model.requests[0].messages[1].content == "[EMAIL_1], [PHONE_1], [EMAIL_1]"
    assert model.requests[1].messages[:2] == model.requests[0].messages     # a cacheable prefix
    assert [m.content for m in model.requests[1].messages[2:]] == ["ask [PHONE_1]", "[EMAIL_2]"]


def test_nothing_to_mask_means_an_unchanged_request() -> None:
    model = ScriptedClient(["{}"])
    original = request(("system", "rules"), ("user", "Refund ORD-1005, ₹14,160.00"))
    MaskingClient(model).complete(original)
    assert model.requests == [original]


def test_provider_errors_pass_through() -> None:
    with pytest.raises(LlmTimeout):
        MaskingClient(ScriptedClient([LlmTimeout("slow")])).complete(request(("user", EMAIL)))


def test_the_map_is_neither_kept_nor_logged(caplog: pytest.LogCaptureFixture,
                                            capsys: pytest.CaptureFixture[str]) -> None:
    client = MaskingClient(ScriptedClient(["[EMAIL_1]"]))
    with caplog.at_level(logging.DEBUG):
        client.complete(request(("user", TEXT)))
    logged = caplog.text + capsys.readouterr().out
    assert "llm_prompt_masked" in logged and "EMAIL" in logged and "PHONE" in logged
    assert EMAIL not in logged and "98765" not in logged
    assert set(vars(client)) == {"inner", "provider", "model"}


# --- whole workflows ------------------------------------------------------------------------------

def test_config_c_creates_the_lead_with_the_real_contact(db: Session) -> None:
    h = HarnessC(db, InMemorySaver())
    h.llm.push(understanding(**LEAD), EXPLAINED)
    run = h.config(MaskingClient(h.llm)).submit(db, actor=h.user("sales.rep1@flowops.local"),
                                                text=TEXT)
    assert run.status == RunStatus.COMPLETED, run.outcome
    assert db.scalar(select(Contact.email).where(Contact.email == EMAIL)) == EMAIL
    assert len(h.llm.requests) == 2
    for i in range(2):
        assert EMAIL not in sent(h.llm, i) and "98765 43210" not in sent(h.llm, i)


def test_config_b_masks_every_turn_and_acts_on_real_values(db: Session) -> None:
    h = HarnessB(db)
    lead = call("create_lead", company_name="Kaveri Textiles", product_sku="FS-STD",
                quantity=30, contact_name="Ravi Kumar", contact_email="[EMAIL_1]")
    h.llm.push(lead, finish(summary="Lead created for [EMAIL_1], phone [PHONE_1]."))
    run = h.run(TEXT, who="sales.rep1@flowops.local", llm=MaskingClient(h.llm))
    assert run.status == RunStatus.COMPLETED, run.outcome
    assert db.scalar(select(Contact.email).where(Contact.email == EMAIL)) == EMAIL
    assert run.outcome is not None and EMAIL in run.outcome["summary"]
    second = sent(h.llm, 1)
    assert "[EMAIL_1]" in second and EMAIL not in second and "98765 43210" not in second
    stored = db.scalars(select(LlmCall.output_json).where(LlmCall.run_id == run.id)).all()
    assert len(stored) == 2
    assert EMAIL not in str(stored) and "98765 43210" not in str(stored)


def test_masking_leaves_config_b_policies_and_tool_catalog_alone(db: Session) -> None:
    plain, hosted = HarnessB(db), HarnessB(db)
    plain.run(TEXT, finish("needs_clarification"))
    hosted.llm.push(finish("needs_clarification"))
    hosted.run(TEXT, llm=MaskingClient(hosted.llm))
    before, after = (h.llm.requests[0].messages[0].content for h in (plain, hosted))
    assert after.startswith(before + "\n\nPersonal details in this conversation")


def test_the_golden_file_covers_every_agent_prompt() -> None:
    prompts = {p.stem for p in (REPO_ROOT / "backend/app/agents/prompts").glob("*.md")}
    assert set(GOLDEN["bodies"]) == prompts - {"tool_loop"}       # Config B: checked above
    assert all(load_prompt(name).version for name in prompts)
