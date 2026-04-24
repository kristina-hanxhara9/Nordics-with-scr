from __future__ import annotations

import csv
from pathlib import Path

from .models import Company

CSV_COLUMNS = [
    "country",
    "reg_no",
    "name",
    "nace_primary",
    "nace_primary_desc",
    "nace_secondary",
    "nace_secondary_desc",
    "legal_form",
    "legal_form_desc",
    "address",
    "postcode",
    "city",
    "municipality",
    "country_code",
    "website",
    "email",
    "phone",
    "employees",
    "share_capital",
    "registration_date",
    "foundation_date",
    "dissolution_date",
    "last_annual_accounts",
    "status",
    "status_detail",
    "vat_registered",
    "in_bankruptcy",
    "under_liquidation",
    "activity_description",
    "source_url",
]


def _s(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def write_csv(path: Path, companies: list[Company]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(CSV_COLUMNS)
        for c in companies:
            writer.writerow([
                _s(c.country),
                _s(c.reg_no),
                _s(c.name),
                _s(c.nace_primary),
                _s(c.nace_primary_desc),
                ";".join(c.nace_secondary or []),
                ";".join(c.nace_secondary_desc or []),
                _s(c.legal_form),
                _s(c.legal_form_desc),
                _s(c.address),
                _s(c.postcode),
                _s(c.city),
                _s(c.municipality),
                _s(c.country_code),
                _s(c.website),
                _s(c.email),
                _s(c.phone),
                _s(c.employees),
                _s(c.share_capital),
                _s(c.registration_date),
                _s(c.foundation_date),
                _s(c.dissolution_date),
                _s(c.last_annual_accounts),
                _s(c.status),
                _s(c.status_detail),
                _s(c.vat_registered),
                _s(c.in_bankruptcy),
                _s(c.under_liquidation),
                _s(c.activity_description),
                _s(c.source_url),
            ])
