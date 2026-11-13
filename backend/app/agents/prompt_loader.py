"""Versioned prompt templates (``app/agents/prompts/*.md``).

Each file starts with a front-matter block naming its ``version``; that string is stored on every
``llm_calls`` row, so a change in behaviour can be traced to the prompt text that caused it.
Changing a prompt's meaning means bumping its version.
"""

import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

PROMPT_DIR = Path(__file__).with_name("prompts")
_FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.DOTALL)


@dataclass(frozen=True)
class Prompt:
    name: str
    version: str
    template: str

    def render(self, **values: str) -> str:
        return self.template.format(**values)


@cache
def load_prompt(name: str) -> Prompt:
    text = (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")
    match = _FRONT_MATTER.match(text)
    if match is None:
        raise ValueError(f"prompt {name} has no front matter")
    meta = dict(line.split(":", 1) for line in match.group(1).splitlines() if ":" in line)
    version = meta.get("version", "").strip()
    if not version:
        raise ValueError(f"prompt {name} has no version")
    return Prompt(name, version, match.group(2).strip())


def fence_untrusted(text: str, tag: str = "request") -> str:
    """Wrap untrusted text in a delimiter it cannot close early."""
    cleaned = re.sub(rf"</?\s*{tag}\s*>", "[removed tag]", text, flags=re.IGNORECASE)
    return f"<{tag}>\n{cleaned}\n</{tag}>"
