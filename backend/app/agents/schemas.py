"""Output contracts for the agent tasks (``01`` §5.1: closed enums, bounded strings).

These are what the model must return. They are deliberately narrow: no free-form "action" field,
no amounts that code would use, no ids outside a list the caller supplies. ``extra="forbid"``
rejects any field the model invents (a model adding ``"approved": true`` fails validation).
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import TicketCategory
from app.workflows.config_a.parser import Intent, Remedy

_STRICT = ConfigDict(extra="forbid", frozen=True)


InvoiceNumbers = Annotated[list[Annotated[str, Field(pattern=r"^INV-\d{4,9}$")]],
                           Field(default_factory=list, max_length=10)]
OrderNumbers = Annotated[list[Annotated[str, Field(pattern=r"^ORD-\d{4,9}$")]],
                         Field(default_factory=list, max_length=10)]
TicketNumbers = Annotated[list[Annotated[str, Field(pattern=r"^TCK-\d{4,9}$")]],
                          Field(default_factory=list, max_length=10)]
QuoteNumbers = Annotated[list[Annotated[str, Field(pattern=r"^QT-\d{4,9}$")]],
                         Field(default_factory=list, max_length=10)]
CustomerNumbers = Annotated[list[Annotated[str, Field(pattern=r"^CUST-\d{4,9}$")]],
                            Field(default_factory=list, max_length=10)]


class Understanding(BaseModel):
    model_config = _STRICT

    intent: Intent
    invoice_numbers: InvoiceNumbers
    order_numbers: OrderNumbers
    ticket_numbers: TicketNumbers
    quote_numbers: QuoteNumbers
    customer_numbers: CustomerNumbers
    payment_references: Annotated[
        list[Annotated[str, Field(pattern=r"^[A-Za-z]{2,6}-(?:[A-Za-z]{2,6}-)?\d{4,12}$")]],
        Field(default_factory=list, max_length=10)]
    amounts: Annotated[list[Annotated[str, Field(pattern=r"^\d{1,12}(?:\.\d{1,2})?$")]],
                       Field(default_factory=list, max_length=10)]
    quantity: Annotated[int, Field(ge=1, le=100_000)] | None = None
    discount_pct: Annotated[str, Field(pattern=r"^\d{1,2}(?:\.\d{1,2})?$")] | None = None
    product_skus: Annotated[list[Annotated[str, Field(max_length=20)]],
                            Field(default_factory=list, max_length=10)]
    category: TicketCategory | None = None
    preference: Remedy | None = None
    rejected_remedies: Annotated[list[Remedy], Field(default_factory=list, max_length=2)]
    company_name: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    contact_email: Annotated[str, Field(max_length=254)] | None = None
    needs_clarification: bool = False
    confidence: Literal["high", "medium", "low"] = "medium"


class Choice(BaseModel):
    """``disambiguate``: one candidate id, or null for "cannot tell"."""

    model_config = _STRICT
    choice_id: Annotated[str, Field(max_length=40)] | None
    reason: Annotated[str, Field(max_length=300)]


class OptionChoice(BaseModel):
    """``select_option``: one eligible option id, or null for "no stated preference"."""

    model_config = _STRICT
    option_id: Annotated[str, Field(max_length=40)] | None
    reason: Annotated[str, Field(max_length=300)]


class Explanation(BaseModel):
    model_config = _STRICT
    explanation: Annotated[str, Field(min_length=1, max_length=1000)]
