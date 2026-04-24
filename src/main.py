from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv

log = logging.getLogger(__name__)

from .filters import classify
from .models import Company, Tier
from .sources.base import Source
from .sources.finland_prh import FinlandSource
from .sources.norway_brreg import NorwaySource
from .sources.sweden_bulk import SwedenSource
from .writers import write_csv

COUNTRIES = ["DK", "SE", "NO", "FI"]
ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "segments.yaml"


def _default_sweden_files() -> list[Path]:
    """Glob data/ for SCB + Bolagsverket bulk files (names include timestamps)."""
    data_dir = ROOT / "data"
    found: list[Path] = []
    for pattern in ("scb_bulkfil*.txt", "bolagsverket_bulkfil*.txt"):
        found.extend(sorted(data_dir.glob(pattern)))
    return found or [data_dir / "scb_bulkfil.txt", data_dir / "bolagsverket_bulkfil.txt"]


DEFAULT_SE_FILES = _default_sweden_files()


def load_config() -> dict:
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def build_source(country: str, sweden_files: list[Path],
                 seg_cfg: dict | None = None) -> Source:
    if country == "NO":
        return NorwaySource()
    if country == "FI":
        return FinlandSource()
    if country == "SE":
        existing = [p for p in sweden_files if p.exists()]
        if not existing:
            raise RuntimeError(
                f"No Swedish bulk files found at {sweden_files}. "
                f"Download from https://bolagsverket.se/apierochoppnadata/"
                f"nedladdningsbarafiler.2517.html or pass --sweden-files."
            )
        return SwedenSource(existing)
    if country == "DK":
        # Prefer Datafordeler FileDownloads when API-key creds are present (full
        # coverage via bulk files); otherwise fall back to cvrapi.dk keyword
        # probing (limited; has a daily quota).
        df_user = os.environ.get("DK_DATAFORDELER_USER", "").strip()
        df_key = os.environ.get("DK_DATAFORDELER_API_KEY", "").strip()
        if df_user and df_key:
            from .sources.denmark_datafordeler import DenmarkDatafordelerSource
            return DenmarkDatafordelerSource(
                username=df_user,
                api_key=df_key,
                cache_dir=ROOT / "data" / "cvr",
            )
        from .sources.denmark_cvrapi import DenmarkCvrApiSource
        keywords = ((seg_cfg or {}).get("keywords", {}) or {}).get("DK", []) or []
        if not keywords:
            raise RuntimeError("DK source needs 'keywords.DK' in segment config")
        log.warning("DK: using cvrapi.dk fallback (set DK_DATAFORDELER_* in .env "
                    "for full-coverage Datafordeler source).")
        return DenmarkCvrApiSource(keywords)
    raise ValueError(f"Unknown country: {country}")


def run_one(country: str, segment: str, seg_cfg: dict, out_dir: Path,
            sweden_files: list[Path]) -> None:
    log = logging.getLogger("main")
    log.info("=== %s / %s ===", country, segment)
    try:
        source = build_source(country, sweden_files, seg_cfg)
    except (RuntimeError, FileNotFoundError) as e:
        log.error("Skipping %s: %s", country, e)
        return

    nace_codes = list(seg_cfg.get("primary_nace", []) or []) + list(
        seg_cfg.get("secondary_nace", []) or []
    )
    tier1: list[Company] = []
    tier2: list[Company] = []
    total = 0
    try:
        for company in source.fetch(nace_codes):
            total += 1
            tier = classify(company, seg_cfg, country)
            if tier is Tier.ONE:
                tier1.append(company)
                tier2.append(company)
            elif tier is Tier.TWO:
                tier2.append(company)
    except Exception as e:
        # Bail without writing — preserves any previously-written CSVs rather
        # than overwriting good data with a zero-row file.
        log.error("%s/%s aborted: %s", country, segment, e)
        return

    write_csv(out_dir / f"{country}_{segment}_tier1.csv", tier1)
    write_csv(out_dir / f"{country}_{segment}_tier2.csv", tier2)
    log.info("%s/%s fetched=%d tier1=%d tier2=%d",
             country, segment, total, len(tier1), len(tier2))


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Nordic business register scraper")
    parser.add_argument("--country", choices=COUNTRIES, help="Only this country (default: all)")
    parser.add_argument("--segment", help="Only this segment (default: all)")
    parser.add_argument("--out", default=str(ROOT / "output"), help="Output directory")
    parser.add_argument("--sweden-files", nargs="+", type=Path, default=DEFAULT_SE_FILES,
                        help="Paths to Swedish bulk txt files (SCB and/or Bolagsverket). "
                             f"Default: {[str(p) for p in DEFAULT_SE_FILES]}")
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=args.log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    cfg = load_config()
    segments = cfg.get("segments", {}) or {}
    if args.segment and args.segment not in segments:
        parser.error(f"Unknown segment: {args.segment}. Available: {sorted(segments)}")

    countries = [args.country] if args.country else COUNTRIES
    segment_names = [args.segment] if args.segment else list(segments.keys())
    out_dir = Path(args.out)

    for country in countries:
        for segment in segment_names:
            run_one(country, segment, segments[segment], out_dir, args.sweden_files)
    return 0


if __name__ == "__main__":
    sys.exit(main())
