from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Tier(Enum):
    ONE = 1
    TWO = 2


@dataclass
class Company:
    # Identity
    country: str
    reg_no: str
    name: str

    # Classification
    nace_primary: str | None = None
    nace_primary_desc: str | None = None
    nace_secondary: list[str] = field(default_factory=list)
    nace_secondary_desc: list[str] = field(default_factory=list)

    # Legal form
    legal_form: str | None = None
    legal_form_desc: str | None = None

    # Address
    address: str | None = None
    postcode: str | None = None
    city: str | None = None
    municipality: str | None = None
    country_code: str | None = None

    # Contact
    website: str | None = None
    email: str | None = None
    phone: str | None = None

    # Business facts
    employees: str | None = None
    share_capital: str | None = None
    registration_date: str | None = None
    foundation_date: str | None = None
    dissolution_date: str | None = None
    last_annual_accounts: str | None = None

    # Status / flags
    status: str | None = None
    status_detail: str | None = None
    vat_registered: str | None = None  # "true"/"false"/None
    in_bankruptcy: str | None = None
    under_liquidation: str | None = None

    # Free-text activity description
    activity_description: str | None = None

    # Provenance
    source_url: str | None = None

    def all_nace(self) -> list[str]:
        codes: list[str] = []
        if self.nace_primary:
            codes.append(self.nace_primary)
        codes.extend(self.nace_secondary)
        return codes
