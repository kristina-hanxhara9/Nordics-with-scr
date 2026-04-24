"""Norway: Brønnøysundregistrene open API (no auth)."""
from __future__ import annotations

import logging
from typing import Iterable

import requests
from tenacity import retry, stop_after_attempt, wait_exponential

from ..models import Company
from .base import Source

log = logging.getLogger(__name__)

API = "https://data.brreg.no/enhetsregisteret/api/enheter"
PAGE_SIZE = 1000
# BRREG rejects requests where (page+1)*size > 10000 with HTTP 400.
MAX_OFFSET = 10_000
HEADERS = {"Accept": "application/json"}


class NorwaySource(Source):
    country = "NO"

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
        # brreg supports naeringskode filter which matches primary or secondary.
        for code in nace_codes:
            page = 0
            while True:
                params = {"naeringskode": code, "size": PAGE_SIZE, "page": page}
                data = self._get(params)
                embedded = data.get("_embedded", {}).get("enheter", [])
                if not embedded:
                    break
                for item in embedded:
                    reg_no = str(item.get("organisasjonsnummer", ""))
                    if not reg_no or reg_no in seen:
                        continue
                    seen.add(reg_no)
                    yield self._to_company(item)
                total_pages = data.get("page", {}).get("totalPages", 0)
                total_elements = data.get("page", {}).get("totalElements", 0)
                page += 1
                if page >= total_pages:
                    break
                if page * PAGE_SIZE >= MAX_OFFSET:
                    log.warning(
                        "NO %s: reached BRREG 10k pagination cap; "
                        "truncated at %d of %d rows",
                        code, page * PAGE_SIZE, total_elements,
                    )
                    break
                log.debug("NO %s page=%d", code, page)

    @staticmethod
    def _normalize_nace(code: str | None) -> str | None:
        """BRREG returns 5-digit codes like '47.780'; segments.yaml uses 4-digit
        '47.78'. Truncate to 4 digits / 'xx.yy' so classifier set-membership works."""
        if not code:
            return None
        s = str(code).strip()
        if "." in s:
            head, tail = s.split(".", 1)
            return f"{head}.{tail[:2]}" if tail else head
        digits = "".join(ch for ch in s if ch.isdigit())
        if len(digits) < 4:
            return None
        return f"{digits[:2]}.{digits[2:4]}"

    @classmethod
    def _to_company(cls, item: dict) -> Company:
        reg_no = str(item.get("organisasjonsnummer", ""))
        addr = item.get("forretningsadresse") or {}

        nk1 = item.get("naeringskode1") or {}
        primary = cls._normalize_nace(nk1.get("kode"))
        primary_desc = nk1.get("beskrivelse")

        secondary: list[str] = []
        secondary_desc: list[str] = []
        for key in ("naeringskode2", "naeringskode3"):
            nk = item.get(key) or {}
            code = cls._normalize_nace(nk.get("kode"))
            if code:
                secondary.append(code)
                secondary_desc.append(nk.get("beskrivelse") or "")

        org_form = item.get("organisasjonsform") or {}
        kapital = item.get("kapital") or {}
        aktivitet = item.get("aktivitet") or []
        formaal = item.get("vedtektsfestetFormaal") or []
        description = " | ".join([*aktivitet, *formaal]).strip() or None

        status_bits: list[str] = []
        if item.get("konkurs"):
            status_bits.append("bankrupt")
        if item.get("underAvvikling"):
            status_bits.append("under_liquidation")
        if item.get("underTvangsavviklingEllerTvangsopplosning"):
            status_bits.append("forced_liquidation")

        slettedato = item.get("slettedato")
        status = "dissolved" if slettedato else ("active" if not status_bits else status_bits[0])
        status_detail = ", ".join(status_bits) or None

        employees = item.get("antallAnsatte")
        share_capital = kapital.get("belop")

        return Company(
            country="NO",
            reg_no=reg_no,
            name=item.get("navn", ""),
            nace_primary=primary,
            nace_primary_desc=primary_desc,
            nace_secondary=secondary,
            nace_secondary_desc=secondary_desc,
            legal_form=org_form.get("kode"),
            legal_form_desc=org_form.get("beskrivelse"),
            address=", ".join(addr.get("adresse", []) or []) or None,
            postcode=addr.get("postnummer"),
            city=addr.get("poststed"),
            municipality=addr.get("kommune"),
            country_code=addr.get("landkode"),
            website=item.get("hjemmeside"),
            email=None,  # brreg does not publish contact info
            phone=None,
            employees=str(employees) if employees is not None else None,
            share_capital=str(share_capital) if share_capital is not None else None,
            registration_date=item.get("registreringsdatoEnhetsregisteret"),
            foundation_date=item.get("stiftelsesdato"),
            dissolution_date=slettedato,
            last_annual_accounts=item.get("sisteInnsendteAarsregnskap"),
            status=status,
            status_detail=status_detail,
            vat_registered="true" if item.get("registrertIMvaregisteret") else "false",
            in_bankruptcy="true" if item.get("konkurs") else "false",
            under_liquidation="true" if item.get("underAvvikling") else "false",
            activity_description=description,
            source_url=f"https://virksomhet.brreg.no/nb/oppslag/enheter/{reg_no}",
        )
