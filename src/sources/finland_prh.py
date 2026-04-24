"""Finland: PRH Avoindata (YTJ) open API v3 (no auth)."""
from __future__ import annotations

import logging
from typing import Iterable

import requests
from tenacity import retry, stop_after_attempt, wait_exponential

from ..models import Company
from .base import Source

log = logging.getLogger(__name__)

API = "https://avoindata.prh.fi/opendata-ytj-api/v3/companies"
# v3 returns up to 100 results per page; the parameter is not tunable.
PAGE_SIZE = 100
HEADERS = {"Accept": "application/json"}


def _to_prh_code(dotted: str) -> str:
    """'47.41' -> '47410' (5-digit, no dot)."""
    raw = dotted.replace(".", "")
    return raw.ljust(5, "0")[:5]


def _dotted_from_code5(code5: str) -> str | None:
    if not code5 or len(code5) < 4:
        return None
    return f"{code5[:2]}.{code5[2:4]}"


def _pick_name(names: list[dict]) -> str:
    # type 1 = current primary trade name; prefer the one with no endDate.
    primary = [n for n in names if str(n.get("type")) == "1" and not n.get("endDate")]
    if primary:
        return primary[0].get("name", "")
    if names:
        return names[0].get("name", "")
    return ""


def _pick_address(addresses: list[dict]) -> dict | None:
    # type 1 = visiting, type 2 = postal. Prefer visiting, current, else any current.
    current = [a for a in addresses if not a.get("endDate")]
    for wanted in (1, 2):
        for a in current:
            if a.get("type") == wanted:
                return a
    return current[0] if current else (addresses[0] if addresses else None)


class FinlandSource(Source):
    country = "FI"

    def __init__(self, session: requests.Session | None = None) -> None:
        self.session = session or requests.Session()
        self.session.headers.update(HEADERS)

    @retry(stop=stop_after_attempt(4), wait=wait_exponential(multiplier=2, min=2, max=16))
    def _get(self, params: dict) -> dict:
        r = self.session.get(API, params=params, timeout=30)
        r.raise_for_status()
        return r.json()

    def fetch(self, nace_codes: list[str]) -> Iterable[Company]:
        seen: set[str] = set()
        for code in nace_codes:
            prh_code = _to_prh_code(code)
            page = 1
            while True:
                params = {"mainBusinessLine": prh_code, "page": page}
                data = self._get(params)
                companies = data.get("companies", []) or []
                if not companies:
                    break
                for item in companies:
                    biz = item.get("businessId") or {}
                    reg_no = str(biz.get("value", ""))
                    if not reg_no or reg_no in seen:
                        continue
                    seen.add(reg_no)
                    yield self._to_company(item)
                if len(companies) < PAGE_SIZE:
                    break
                page += 1
                log.debug("FI %s page=%d", prh_code, page)

    @staticmethod
    def _desc(descriptions: list[dict] | None, lang_pref: tuple[str, ...] = ("3", "1", "2")) -> str | None:
        """Pick description by language. PRH: 1=fi, 2=sv, 3=en."""
        if not descriptions:
            return None
        for lang in lang_pref:
            for d in descriptions:
                if str(d.get("languageCode")) == lang and d.get("description"):
                    return d["description"]
        for d in descriptions:
            if d.get("description"):
                return d["description"]
        return None

    @classmethod
    def _to_company(cls, item: dict) -> Company:
        biz = item.get("businessId") or {}
        reg_no = str(biz.get("value", ""))
        name = _pick_name(item.get("names", []) or [])

        main_bl = item.get("mainBusinessLine") or {}
        primary = _dotted_from_code5(str(main_bl.get("type", "")))
        primary_desc = cls._desc(main_bl.get("descriptions"))

        # v3 does not expose secondary business lines in the list response.
        secondary: list[str] = []
        secondary_desc: list[str] = []

        # Current company form
        legal_form = None
        legal_form_desc = None
        forms = item.get("companyForms") or []
        current_forms = [f for f in forms if not f.get("endDate")]
        if current_forms:
            f = current_forms[0]
            legal_form = str(f.get("type")) if f.get("type") else None
            legal_form_desc = cls._desc(f.get("descriptions"))
        elif forms:
            f = forms[-1]
            legal_form = str(f.get("type")) if f.get("type") else None
            legal_form_desc = cls._desc(f.get("descriptions"))

        addr = _pick_address(item.get("addresses", []) or []) or {}
        street = addr.get("street") or None
        building = addr.get("buildingNumber") or ""
        street_full = f"{street} {building}".strip() if street else None
        post_offices = addr.get("postOffices") or []
        city = post_offices[0].get("city") if post_offices else None
        municipality = post_offices[0].get("municipalityCode") if post_offices else None

        # Latest "trade register" entry description as status_detail
        status_detail = None
        entries = item.get("registeredEntries") or []
        current_entries = [e for e in entries if not e.get("endDate")]
        if current_entries:
            status_detail = cls._desc(current_entries[0].get("descriptions"))

        return Company(
            country="FI",
            reg_no=reg_no,
            name=name,
            nace_primary=primary,
            nace_primary_desc=primary_desc,
            nace_secondary=secondary,
            nace_secondary_desc=secondary_desc,
            legal_form=legal_form,
            legal_form_desc=legal_form_desc,
            address=street_full,
            postcode=addr.get("postCode") or None,
            city=city,
            municipality=str(municipality) if municipality is not None else None,
            country_code="FI",
            website=None,  # PRH open data does not publish websites
            email=None,
            phone=None,
            registration_date=biz.get("registrationDate"),
            foundation_date=item.get("registrationDate"),
            dissolution_date=item.get("endDate"),
            status="dissolved" if item.get("endDate") else "active",
            status_detail=status_detail,
            source_url=f"https://tietopalvelu.ytj.fi/yritystiedot.aspx?yavain=&ytunnus={reg_no}",
        )
