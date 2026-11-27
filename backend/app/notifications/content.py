"""The words in each email: subject, plain text and a minimal escaped HTML version.

Rules (handbook Ch. 14): no secrets, no customer contact details (company names and business
numbers only), amounts in rupees with Indian grouping, and a link to the exact record so the reader
can act. Links use ``FLOWOPS_PUBLIC_URL``; without it the path alone is shown.
"""

from dataclasses import dataclass
from decimal import Decimal
from html import escape


@dataclass(frozen=True)
class Email:
    subject: str
    text: str
    html: str


def rupees(value: Decimal | str | None) -> str:
    """₹1,41,600.00: lakh/crore grouping, as Indian businesses write amounts."""
    if value is None:
        return "—"
    amount = Decimal(value).quantize(Decimal("0.01"))
    sign = "-" if amount < 0 else ""
    whole, paise = f"{abs(amount):.2f}".split(".")
    head, last3 = whole[:-3], whole[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return f"{sign}₹{','.join([*groups, last3])}.{paise}"


def link(public_url: str, path: str) -> str:
    return f"{public_url.rstrip('/')}{path}" if public_url else path


def build(subject: str, lines: list[str], action: tuple[str, str] | None, *,
          footer: str = "You get this email because of your role in FlowOps.") -> Email:
    """``lines`` are plain sentences; ``action`` is (label, url)."""
    text = "\n\n".join([*lines, *([f"{action[0]}: {action[1]}"] if action else []), "--", footer])
    paragraphs = "".join(f"<p>{escape(line)}</p>" for line in lines)
    button = (f'<p><a href="{escape(action[1], quote=True)}" style="display:inline-block;'
              'padding:10px 16px;background:#4f46e5;color:#ffffff;border-radius:6px;'
              f'text-decoration:none">{escape(action[0])}</a></p>') if action else ""
    html = ('<!doctype html><html><body style="font-family:system-ui,-apple-system,Segoe UI,'
            'sans-serif;color:#0f172a;line-height:1.5;max-width:560px">'
            f"{paragraphs}{button}"
            f'<p style="color:#64748b;font-size:12px">{escape(footer)}</p></body></html>')
    return Email(subject[:200], text, html)
