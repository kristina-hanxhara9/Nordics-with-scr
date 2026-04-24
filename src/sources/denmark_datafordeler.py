"""Denmark: CVR via Datafordeler FileDownloads API.

Free path — requires a Datafordeler self-service account + an IT-system API
key + the originating public IP whitelisted on that IT-system. Endpoints:
  GET https://api.datafordeler.dk/FileDownloads/GetAvailableFileDownloads?Register=CVR&apiKey=<key>
  GET https://api.datafordeler.dk/FileDownloads/GetFile?id=<fileId>&apiKey=<key>

Subscribe (once) to these CVR entities in Datafordeler Selvbetjening:
  Virksomhed, Navn, Branche, Virksomhedsform, Beliggenhedsadresse,
  Telefonnummer, E-mailadresse, Beskæftigelse.

Downloaded ZIPs are cached under data/cvr/ and reused on subsequent runs.
Browse-by-NACE is done locally after parsing the Virksomhed file (which
carries `virksomhedMetadata.nyesteHovedbranche.branchekode`). The separate
Name / Address / Form / Phone / Email / Employment entity files are joined
on cvrNummer so contact + employee data fills the Company columns.
"""
from __future__ import annotations

import json
import logging
import os
import re
import zipfile
from pathlib import Path
from typing import Iterable, Iterator

import requests
from tenacity import retry, stop_after_attempt, wait_exponential

from ..models import Company
from .base import Source

log = logging.getLogger(__name__)

API_ROOT = "https://api.datafordeler.dk/FileDownloads"
# Map entity name substrings (as they appear in GetAvailableFileDownloads)
# to the canonical kind we use internally.
ENTITY_HINTS: dict[str, str] = {
    "virksomhed": "virksomhed",
    "navn": "navn",
    "branche": "branche",
    "virksomhedsform": "form",
    "beliggenhedsadresse": "address",
    "telefonnummer": "phone",
    "telefon": "phone",
    "emailadresse": "email",
    "e-mail": "email",
    "beskaeftigelse": "employees",
    "beskæftigelse": "employees",
}


def _dotted_from_branchekode(code: str | None) -> str | None:
    """'477410' -> '47.74'. None if not 4-6 digit numeric."""
    if not code:
        return None
    s = str(code).strip()
    if not s.isdigit() or len(s) < 4:
        return None
    return f"{s[:2]}.{s[2:4]}"


def _pick_current(lst: list[dict], date_key_start: str = "periode") -> dict | None:
    """From a list of historical value records, pick the one without an end date."""
    if not lst:
        return None
    for item in lst:
        periode = item.get(date_key_start) or {}
        if not periode.get("gyldigTil"):
            return item
    return lst[-1]


def _classify_file(name: str) -> str | None:
    low = name.lower()
    for hint, kind in ENTITY_HINTS.items():
        if hint in low:
            return kind
    return None


class DenmarkDatafordelerSource(Source):
    """Reads CVR bulk files downloaded from Datafordeler FileDownloads.

    If any required entity file is missing from the local cache, downloads
    the latest version from the API before parsing.
    """

    country = "DK"

    def __init__(self, username: str, api_key: str, cache_dir: Path,
                 session: requests.Session | None = None) -> None:
        self.username = username
        self.api_key = api_key
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.session = session or requests.Session()

    # ------------------------------------------------------------------ API
    @retry(stop=stop_after_attempt(4), wait=wait_exponential(multiplier=2, min=2, max=30))
    def _list_available(self) -> list[dict]:
        r = self.session.get(
            f"{API_ROOT}/GetAvailableFileDownloads",
            params={"Register": "CVR", "apiKey": self.api_key},
            timeout=60,
        )
        if r.status_code == 401:
            raise RuntimeError(
                "Datafordeler 401: " + (r.json().get("detail", r.text) if r.content else "")
                + "  → Check that your IT-system whitelists your current public IP."
            )
        r.raise_for_status()
        data = r.json()
        # API returns either a list, or {"fileDownloads": [...]} depending on version.
        if isinstance(data, dict):
            for key in ("fileDownloads", "FileDownloads", "files", "items"):
                if key in data and isinstance(data[key], list):
                    return data[key]
        if isinstance(data, list):
            return data
        return []

    @retry(stop=stop_after_attempt(4), wait=wait_exponential(multiplier=2, min=4, max=60))
    def _download_file(self, file_info: dict, dest: Path) -> Path:
        file_id = (file_info.get("fileId") or file_info.get("FileId")
                   or file_info.get("id") or file_info.get("Id"))
        if not file_id:
            raise RuntimeError(f"File entry has no id: {file_info}")
        url = f"{API_ROOT}/GetFile"
        params = {"id": file_id, "apiKey": self.api_key}
        log.info("  downloading %s -> %s", file_info.get("fileName") or file_id, dest.name)
        with self.session.get(url, params=params, stream=True, timeout=600) as r:
            r.raise_for_status()
            tmp = dest.with_suffix(dest.suffix + ".part")
            with tmp.open("wb") as f:
                for chunk in r.iter_content(chunk_size=1 << 20):
                    if chunk:
                        f.write(chunk)
            tmp.rename(dest)
        return dest

    # ------------------------------------------------------ File resolution
    def _resolve_local_files(self) -> dict[str, Path]:
        """Return kind -> local zip path, downloading missing entities."""
        available = self._list_available()
        if not available:
            raise RuntimeError(
                "Datafordeler returned 0 available CVR files. "
                "Subscribe to CVR entities in Datafordeler Selvbetjening first."
            )

        kinds: dict[str, Path] = {}
        for entry in available:
            name = (entry.get("fileName") or entry.get("FileName")
                    or entry.get("name") or "")
            kind = _classify_file(name)
            if not kind or kind in kinds:
                continue
            # Local cache path keyed on file name (preserves version timestamps).
            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", name) or f"{kind}.zip"
            local = self.cache_dir / safe
            if not local.exists():
                self._download_file(entry, local)
            kinds[kind] = local

        if "virksomhed" not in kinds:
            raise RuntimeError(
                "No 'Virksomhed' file in your Datafordeler subscription. "
                "Add at least the Virksomhed entity and re-run."
            )
        log.info("DK Datafordeler file cache: %s", {k: v.name for k, v in kinds.items()})
        return kinds

    # ----------------------------------------------------------- Parsing
    @staticmethod
    def _iter_json_records(zip_path: Path) -> Iterator[dict]:
        """Iterate JSON objects from a CVR bulk zip. Handles:
           - NDJSON (one object per line)
           - Single large JSON array
           - Multiple inner files of either variety.
        """
        with zipfile.ZipFile(zip_path) as zf:
            for inner in zf.namelist():
                if inner.endswith("/"):
                    continue
                with zf.open(inner) as fh:
                    # Peek at first non-whitespace char to decide mode.
                    head = fh.read(1)
                    while head and head in b" \r\n\t":
                        head = fh.read(1)
                    if not head:
                        continue
                    if head == b"[":
                        # Single big JSON array — read it all. Fine for small entity files.
                        rest = fh.read()
                        data = json.loads(b"[" + rest)
                        for item in data:
                            if isinstance(item, dict):
                                yield item
                    else:
                        # NDJSON — current char is start of first object; re-open.
                        pass
            # NDJSON pass (re-open the zip to stream line-by-line without buffering)
        with zipfile.ZipFile(zip_path) as zf:
            for inner in zf.namelist():
                if inner.endswith("/"):
                    continue
                with zf.open(inner) as fh:
                    first = True
                    for raw in fh:
                        if first:
                            first = False
                            stripped = raw.lstrip()
                            if stripped.startswith(b"["):
                                break  # handled by the array branch above
                        line = raw.strip()
                        if not line or line in (b"[", b"]", b","):
                            continue
                        if line.endswith(b","):
                            line = line[:-1]
                        try:
                            obj = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(obj, dict):
                            yield obj

    # ----------------------------------------------- Entity-specific extract
    @staticmethod
    def _idx_phone(path: Path) -> dict[str, str]:
        out: dict[str, str] = {}
        for rec in DenmarkDatafordelerSource._iter_json_records(path):
            cvr = str(rec.get("enhedsNummer") or rec.get("cvrNummer") or "")
            val = rec.get("kontaktoplysning") or rec.get("telefonNummer") or rec.get("nummer")
            if cvr and val and cvr not in out:
                out[cvr] = str(val)
        return out

    @staticmethod
    def _idx_email(path: Path) -> dict[str, str]:
        out: dict[str, str] = {}
        for rec in DenmarkDatafordelerSource._iter_json_records(path):
            cvr = str(rec.get("enhedsNummer") or rec.get("cvrNummer") or "")
            val = rec.get("kontaktoplysning") or rec.get("emailadresse")
            if cvr and val and cvr not in out:
                out[cvr] = str(val)
        return out

    @staticmethod
    def _idx_employees(path: Path) -> dict[str, str]:
        out: dict[str, str] = {}
        for rec in DenmarkDatafordelerSource._iter_json_records(path):
            cvr = str(rec.get("enhedsNummer") or rec.get("cvrNummer") or "")
            if not cvr:
                continue
            # CVR "Beskæftigelse" records have either antalAnsatte or intervalKodeAntalAnsatte
            val = (rec.get("antalAnsatte")
                   or rec.get("intervalKodeAntalAnsatteBruttoaarsvaerk")
                   or rec.get("intervalKodeAntalAnsatte"))
            if val is not None and cvr not in out:
                out[cvr] = str(val)
        return out

    # -------------------------------------------------------- Source.fetch
    def fetch(self, nace_codes: list[str]) -> Iterable[Company]:
        target_branche = set()
        for c in nace_codes:
            raw = c.replace(".", "")
            # Branche codes in CVR are 6-digit (e.g. 477410). Accept 4- and 6-digit.
            target_branche.add(raw.ljust(6, "0"))
            target_branche.add(raw[:4])

        files = self._resolve_local_files()

        # Build side indexes (optional entities).
        log.info("DK: indexing side tables…")
        phone_by_cvr = self._idx_phone(files["phone"]) if "phone" in files else {}
        email_by_cvr = self._idx_email(files["email"]) if "email" in files else {}
        employees_by_cvr = self._idx_employees(files["employees"]) if "employees" in files else {}

        log.info("DK: streaming Virksomhed (phone idx=%d, email idx=%d, employees idx=%d)…",
                 len(phone_by_cvr), len(email_by_cvr), len(employees_by_cvr))

        yielded = 0
        for rec in self._iter_json_records(files["virksomhed"]):
            # CVR "Vrvirksomhed" records have cvrNummer at top-level + all-history arrays
            # plus a virksomhedMetadata object with "nyeste*" current values.
            cvr = rec.get("cvrNummer")
            if cvr is None:
                cvr = rec.get("enhedsNummer")
            if cvr is None:
                continue
            cvr = str(cvr)

            meta = rec.get("virksomhedMetadata") or {}
            hb = meta.get("nyesteHovedbranche") or {}
            branche = str(hb.get("branchekode") or "").strip()
            if target_branche and branche and not (
                branche in target_branche or branche[:4] in target_branche
            ):
                continue

            navn = (meta.get("nyesteNavn") or {}).get("navn") or ""
            vform = meta.get("nyesteVirksomhedsform") or {}
            addr = meta.get("nyesteBeliggenhedsadresse") or {}
            status = (meta.get("nyesteStatus") or {})
            stiftelses = meta.get("stiftelsesDato") or rec.get("stiftelsesDato")
            ophoers = meta.get("nyesteStatus", {}).get("statuskode") if isinstance(meta.get("nyesteStatus"), dict) else None

            # Secondary branches (bibranche1/2/3 as current)
            secondary: list[str] = []
            secondary_desc: list[str] = []
            for key in ("nyesteBibranche1", "nyesteBibranche2", "nyesteBibranche3"):
                b = meta.get(key) or {}
                code = _dotted_from_branchekode(b.get("branchekode"))
                if code:
                    secondary.append(code)
                    secondary_desc.append(b.get("branchetekst") or "")

            # Compose street address
            street_parts = [
                addr.get("vejnavn") or "",
                str(addr.get("husnummerFra") or ""),
                addr.get("bogstavFra") or "",
            ]
            street = " ".join(p for p in street_parts if p).strip() or None
            if addr.get("etage") or addr.get("sidedoer"):
                suffix = ", ".join(p for p in (addr.get("etage"), addr.get("sidedoer")) if p)
                street = f"{street}, {suffix}" if street else suffix

            is_dissolved = bool(meta.get("nyesteStatus", {}).get("statustekst", "")
                                 .lower().startswith("ophørt")) if isinstance(meta.get("nyesteStatus"), dict) else False

            yield Company(
                country="DK",
                reg_no=cvr,
                name=navn,
                nace_primary=_dotted_from_branchekode(branche),
                nace_primary_desc=hb.get("branchetekst"),
                nace_secondary=secondary,
                nace_secondary_desc=secondary_desc,
                legal_form=str(vform.get("virksomhedsformkode") or "") or None,
                legal_form_desc=vform.get("kortBeskrivelse") or vform.get("langBeskrivelse"),
                address=street,
                postcode=str(addr.get("postnummer") or "") or None,
                city=addr.get("postdistrikt"),
                municipality=addr.get("kommune", {}).get("kommuneNavn") if isinstance(addr.get("kommune"), dict) else None,
                country_code="DK",
                website=None,  # CVR bulk does not publish websites
                email=email_by_cvr.get(cvr),
                phone=phone_by_cvr.get(cvr),
                employees=employees_by_cvr.get(cvr),
                share_capital=None,
                registration_date=stiftelses,
                foundation_date=stiftelses,
                dissolution_date=meta.get("nyesteStatus", {}).get("gyldigFra") if is_dissolved else None,
                status="dissolved" if is_dissolved else "active",
                status_detail=(meta.get("nyesteStatus") or {}).get("statustekst"),
                source_url=f"https://datacvr.virk.dk/enhed/virksomhed/{cvr}",
            )
            yielded += 1

        log.info("DK: yielded %d companies matching NACE filter", yielded)
