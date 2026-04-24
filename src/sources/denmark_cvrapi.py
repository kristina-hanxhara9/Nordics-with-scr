"""Denmark: cvrapi.dk free single-lookup API.

cvrapi.dk does not support browse-by-branche. It returns one best fuzzy match
per search term. We probe with each DK keyword in the segment config and
collect unique VATs; the classifier then filters by NACE + keyword as usual.
Expect a handful of well-known brands per segment, not full coverage.
"""
from __future__ import annotations

import logging
import time
from typing import Iterable

import requests
from tenacity import retry, stop_after_attempt, wait_exponential

from ..models import Company
from .base import Source

log = logging.getLogger(__name__)


class QuotaExceeded(RuntimeError):
    """cvrapi.dk free-tier daily quota has been hit."""


API = "https://cvrapi.dk/api"
# cvrapi.dk asks identification by User-Agent with contact email.
HEADERS = {
    "User-Agent": "nordics-market-research/0.1 (kristinazhi97@gmail.com)",
    "Accept": "application/json",
}
# cvrapi.dk stated rate cap is "a few req/sec"; we stay well below.
SLEEP_SECS = 0.2


def _dot(code: int | str | None) -> str | None:
    """cvrapi industrycode is up to 6 digits (e.g. 477410 → '47.74')."""
    if code is None:
        return None
    s = str(code).strip()
    if not s.isdigit() or len(s) < 4:
        return None
    return f"{s[:2]}.{s[2:4]}"


class DenmarkCvrApiSource(Source):
    country = "DK"

    def __init__(self, keywords: list[str], session: requests.Session | None = None) -> None:
        self.keywords = list(dict.fromkeys(keywords))  # dedupe, preserve order
        self.session = session or requests.Session()
        self.session.headers.update(HEADERS)

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=8))
    def _search(self, term: str) -> dict | None:
        r = self.session.get(
            API, params={"search": term, "country": "dk"}, timeout=15
        )
        if r.status_code == 404:
            return None
        r.raise_for_status()
        data = r.json()
        if not isinstance(data, dict):
            return None
        err = data.get("error")
        if err == "QUOTA_EXCEEDED":
            # Fatal — don't keep hammering and don't let main.py overwrite
            # existing CSVs with an empty result.
            raise QuotaExceeded(data.get("message") or "cvrapi.dk quota exceeded")
        if err:
            return None
        return data or None

    def fetch(self, nace_codes: list[str]) -> Iterable[Company]:
        # nace_codes unused — cvrapi.dk has no browse-by-branche endpoint.
        # The segment classifier re-applies NACE + keyword filters after we yield.
        seen: set[int] = set()
        for kw in self.keywords:
            try:
                data = self._search(kw)
            except QuotaExceeded:
                raise
            except Exception as e:
                log.warning("DK cvrapi search %r failed: %s", kw, e)
                data = None
            time.sleep(SLEEP_SECS)
            if not data:
                continue
            vat = data.get("vat")
            if not vat or vat in seen:
                continue
            seen.add(vat)
            yield self._to_company(data)

    @staticmethod
    def _to_company(data: dict) -> Company:
        vat = str(data.get("vat") or "")
        primary = _dot(data.get("industrycode"))
        primary_desc = data.get("industrydesc")

        employees = data.get("employees")
        companycode = data.get("companycode")
        bankrupt = data.get("creditbankrupt")
        enddate = data.get("enddate")

        if enddate:
            status = "dissolved"
        elif bankrupt:
            status = "bankrupt"
        else:
            status = "active"

        return Company(
            country="DK",
            reg_no=vat,
            name=data.get("name") or "",
            nace_primary=primary,
            nace_primary_desc=primary_desc,
            nace_secondary=[],
            nace_secondary_desc=[],
            legal_form=str(companycode) if companycode is not None else None,
            legal_form_desc=data.get("companydesc"),
            address=data.get("address"),
            postcode=str(data.get("zipcode") or "") or None,
            city=data.get("city"),
            country_code="DK",
            website=None,
            email=data.get("email"),
            phone=str(data.get("phone")) if data.get("phone") else None,
            employees=str(employees) if employees is not None else None,
            registration_date=data.get("startdate"),
            foundation_date=data.get("startdate"),
            dissolution_date=enddate,
            status=status,
            status_detail=data.get("creditstatus"),
            in_bankruptcy="true" if bankrupt else "false",
            source_url=f"https://datacvr.virk.dk/enhed/virksomhed/{vat}",
        )
