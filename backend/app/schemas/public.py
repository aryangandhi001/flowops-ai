"""The public website contract (docs/architecture/04-api-contracts.md §2.7)."""

import datetime as dt
import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field

from app.core.text import SKU_PATTERN, clean_line, clean_text
from app.services.sales.enquiries import MAX_QUANTITY

_PHONE = re.compile(r"^\+?[0-9 ()./-]{6,24}$")
_EMAIL = re.compile(r"^[^@\s\"<>,;:()\[\]\\]{1,64}@(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
                    r"[a-z]{2,63}$", re.IGNORECASE)


def _line(value: object) -> object:
    return clean_line(value) if isinstance(value, str) else value


def _text(value: object) -> object:
    return clean_text(value) if isinstance(value, str) else value


def _optional_line(value: object) -> object:
    return _line(value) or None        # an empty form field means "not given"


def _email(value: str) -> str:
    if not _EMAIL.match(value):
        raise ValueError("enter an email address such as name@company.com")
    return value.lower()


def _phone(value: str | None) -> str | None:
    if value is not None and (not _PHONE.match(value) or sum(c.isdigit() for c in value) < 6):
        raise ValueError("enter a phone number such as +91 98765 43210")
    return value


class PublicProduct(BaseModel):
    sku: str
    name: str


class PublicCatalog(BaseModel):
    items: list[PublicProduct]
    max_quantity: int = MAX_QUANTITY


class PublicEnquiry(BaseModel):
    """What the form sends. Lengths and characters are checked after cleaning, and an unknown
    field is refused, so a caller cannot reach a server-side option."""

    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, BeforeValidator(_line), Field(min_length=2, max_length=120)]
    company: Annotated[str, BeforeValidator(_line), Field(min_length=2, max_length=160)]
    email: Annotated[str, BeforeValidator(_line), Field(max_length=254), AfterValidator(_email)]
    phone: Annotated[str | None, BeforeValidator(_optional_line), Field(max_length=25),
                     AfterValidator(_phone)] = None
    product_sku: Annotated[str, Field(pattern=SKU_PATTERN)]
    quantity: Annotated[int, Field(ge=1, le=MAX_QUANTITY)]
    message: Annotated[str, BeforeValidator(_text), Field(max_length=2000)] = ""
    # Honeypot: hide this input from people (off-screen, tabindex -1, autocomplete off). Only a
    # bot that fills in every field sends a value; the enquiry is then set aside for a person.
    homepage: Annotated[str, Field(max_length=500)] = ""


class PublicEnquiryReceipt(BaseModel):
    reference: str
    status: Literal["received"]
    message: str
    received_at: dt.datetime
