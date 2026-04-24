"""Combine all CSV files in output/ into a single .xlsx.

Layout: one sheet per (country, segment), containing BOTH tier-1 and tier-2
rows with a leading `Tier` column. Sheets are ordered by segment then country
(e.g. DK_opticians, FI_opticians, NO_opticians, SE_opticians, DK_computer_...).

Also writes an Overview sheet covering:
  • data sources per country (what each API can and can't give)
  • Denmark coverage problem + what it needs to work fully
  • NACE / SIC codes per segment
  • keywords per segment per country
  • per-sheet row counts
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd
import yaml
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT = ROOT / "output"
DEFAULT_OUTPUT = ROOT / "output" / "nordics_combined.xlsx"
CONFIG_PATH = ROOT / "config" / "segments.yaml"

COUNTRIES = ["DK", "FI", "NO", "SE"]

DATA_SOURCE_NOTES = {
    "SE": ("Bolagsverket + SCB bulk .txt files (offline, free). Full coverage "
           "once files are downloaded into data/. No websites/emails/phones — "
           "SE bulk files do not include contact info."),
    "NO": ("Brønnøysundregistrene (Brreg) open JSON API (free, no auth). Full "
           "coverage, browse-by-NACE supported. Includes legal form, share "
           "capital, foundation date, bankruptcy flags, activity description. "
           "No emails/phones — brreg does not publish contact info."),
    "FI": ("PRH Avoindata / YTJ v3 open API (free, no auth). Full coverage, "
           "browse-by-mainBusinessLine supported. Multilingual descriptions "
           "(fi/sv/en). No websites/emails/phones — PRH does not publish "
           "contact info."),
    "DK": ("cvrapi.dk free single-lookup API. Per-VAT detail IS rich (phone, "
           "email, employees, industry, company form) but there is NO "
           "browse-by-branche endpoint on the free tier. We probe with DK "
           "keywords from segments.yaml and keep unique VATs, so results are "
           "a small hand-picked set of well-known brands, NOT full coverage."),
}

DENMARK_PROBLEM = [
    "cvrapi.dk free tier has NO browse-by-NACE endpoint, so we cannot pull "
    "every DK company with a given SIC code.",
    "Workaround in this project: call the single-lookup endpoint once per DK "
    "keyword from segments.yaml. Each call returns at most one best fuzzy "
    "match. Free-tier daily quota can also trigger QUOTA_EXCEEDED.",
    "Consequence: DK sheets list a handful of well-known brands (Synoptik, "
    "HTH, Proshop, etc.), not a market census.",
]

DENMARK_TO_FIX = [
    ("Register a free Datafordeler account",
     "Go to https://datafordeler.dk/ → create a user (free) → create a "
     "'service user' under 'Brugere'. You get a username + password. "
     "CVR on Datafordeler is free for non-commercial use."),
    ("Subscribe to the CVR service",
     "In Datafordeler self-service, add subscription to 'CVR' "
     "(Erhvervsstyrelsen). This enables the distribution endpoint."),
    ("Use the distribution endpoint",
     "POST Elasticsearch DSL queries to "
     "https://distribution.virk.dk/cvr-permanent/virksomhed/_search with "
     "HTTP Basic auth (service user credentials). Filter by "
     "Vrvirksomhed.virksomhedMetadata.nyesteHovedbranche.branchekode for "
     "browse-by-NACE. This gives full DK coverage equivalent to what we "
     "get from brreg/PRH for NO/FI."),
    ("Store credentials in .env",
     "Add DK_DATAFORDELER_USER and DK_DATAFORDELER_PASS to .env. Swap "
     "src/sources/denmark_cvrapi.py for a new DenmarkDatafordelerSource "
     "that calls the distribution endpoint. Keep cvrapi.dk as a fallback."),
    ("Alternative: bulk CVR download",
     "Datafordeler also offers a free daily CVR bulk dump (~4-5 GB JSON). "
     "One-time download, local parse, full coverage — analogous to the "
     "Swedish bulk-file approach already used in this repo."),
    ("Avoid paid APIs",
     "cvrapi.dk, virk.dk Indhold, virk.dk Abonnement and virk.dk Pro are "
     "paid options we are NOT using per project policy."),
]


def sheet_name_for(base: str, used: set[str]) -> str:
    name = base[:31]
    for char in "[]:*?/\\":
        name = name.replace(char, "_")
    orig, i = name, 1
    while name in used:
        suffix = f"_{i}"
        name = orig[: 31 - len(suffix)] + suffix
        i += 1
    used.add(name)
    return name


def load_segments() -> dict:
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        return (yaml.safe_load(f) or {}).get("segments", {}) or {}


def read_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    return df


def build_segment_country_df(input_dir: Path, country: str, segment: str) -> pd.DataFrame:
    """Merge tier1 + tier2 CSVs into one frame with a leading Tier column."""
    t1 = read_csv(input_dir / f"{country}_{segment}_tier1.csv")
    t2 = read_csv(input_dir / f"{country}_{segment}_tier2.csv")
    if t2.empty and t1.empty:
        return pd.DataFrame()

    # tier2 is the full set (tier1 rows are also written into tier2 by main.py).
    # If t2 is empty but t1 isn't, fall back to t1.
    full = t2 if not t2.empty else t1
    tier1_ids = set(t1.get("reg_no", pd.Series(dtype=str)).astype(str))
    full = full.copy()
    if "reg_no" in full.columns:
        full.insert(0, "Tier",
                    full["reg_no"].astype(str).map(
                        lambda r: "Tier 1" if r in tier1_ids else "Tier 2"))
    else:
        full.insert(0, "Tier", "Tier 2")
    return full


def _autosize(ws, df: pd.DataFrame, max_width: int = 50) -> None:
    for i, col in enumerate(df.columns, start=1):
        try:
            sample = df[col].astype(str).head(200)
            width = min(max(len(str(col)), int(sample.str.len().max() or 0)) + 2, max_width)
        except Exception:
            width = 18
        ws.column_dimensions[get_column_letter(i)].width = width


def write_overview(writer: pd.ExcelWriter, segments: dict,
                   sheet_row_counts: list[tuple[str, int, int, int]]) -> None:
    wb = writer.book
    ws = wb.create_sheet("Overview", 0)

    bold = Font(bold=True)
    header_font = Font(bold=True, color="FFFFFF", size=12)
    header_fill = PatternFill("solid", fgColor="305496")
    section_font = Font(bold=True, size=11, color="305496")
    wrap = Alignment(wrap_text=True, vertical="top")

    row = 1
    ws.cell(row=row, column=1, value="Nordics Market Research — Combined Overview").font = Font(bold=True, size=14)
    row += 2

    # --- Data sources per country ---
    ws.cell(row=row, column=1, value="Data sources per country").font = section_font
    row += 1
    for c, h in enumerate(["Country", "Source & coverage"], start=1):
        cell = ws.cell(row=row, column=c, value=h)
        cell.font = header_font; cell.fill = header_fill
    row += 1
    for country in COUNTRIES:
        ws.cell(row=row, column=1, value=country).font = bold
        cell = ws.cell(row=row, column=2, value=DATA_SOURCE_NOTES[country])
        cell.alignment = wrap
        row += 1
    row += 1

    # --- Denmark problem ---
    ws.cell(row=row, column=1, value="Why Denmark (DK) results are sparse").font = section_font
    row += 1
    for item in DENMARK_PROBLEM:
        ws.cell(row=row, column=1, value="•")
        cell = ws.cell(row=row, column=2, value=item)
        cell.alignment = wrap
        row += 1
    row += 1

    # --- What Denmark needs to work ---
    ws.cell(row=row, column=1, value="What Denmark needs to work fully (free path)").font = section_font
    row += 1
    for c, h in enumerate(["Step", "How"], start=1):
        cell = ws.cell(row=row, column=c, value=h)
        cell.font = header_font; cell.fill = header_fill
    row += 1
    for step, how in DENMARK_TO_FIX:
        ws.cell(row=row, column=1, value=step).font = bold
        cell = ws.cell(row=row, column=2, value=how)
        cell.alignment = wrap
        row += 1
    row += 1

    # --- Segments: SIC/NACE codes ---
    ws.cell(row=row, column=1, value="Segments — NACE / SIC codes").font = section_font
    row += 1
    for c, h in enumerate(["Segment", "Primary NACE", "Secondary NACE"], start=1):
        cell = ws.cell(row=row, column=c, value=h)
        cell.font = header_font; cell.fill = header_fill
    row += 1
    for seg_name, seg_cfg in segments.items():
        ws.cell(row=row, column=1, value=seg_name).font = bold
        ws.cell(row=row, column=2, value=", ".join(seg_cfg.get("primary_nace", []) or []))
        ws.cell(row=row, column=3, value=", ".join(seg_cfg.get("secondary_nace", []) or []))
        row += 1
    row += 1

    # --- Keywords per segment per country ---
    ws.cell(row=row, column=1, value="Segments — keywords per country").font = section_font
    row += 1
    for c, h in enumerate(["Segment", "Country", "Keywords"], start=1):
        cell = ws.cell(row=row, column=c, value=h)
        cell.font = header_font; cell.fill = header_fill
    row += 1
    for seg_name, seg_cfg in segments.items():
        kw_map = seg_cfg.get("keywords", {}) or {}
        for country in COUNTRIES:
            kws = kw_map.get(country, []) or []
            ws.cell(row=row, column=1, value=seg_name)
            ws.cell(row=row, column=2, value=country)
            cell = ws.cell(row=row, column=3, value=", ".join(kws))
            cell.alignment = wrap
            row += 1
    row += 1

    # --- Sheet index (sheet, tier1, tier2, total) ---
    ws.cell(row=row, column=1, value="Sheets in this workbook").font = section_font
    row += 1
    for c, h in enumerate(["Sheet", "Tier 1 rows", "Tier 2 only rows", "Total rows"], start=1):
        cell = ws.cell(row=row, column=c, value=h)
        cell.font = header_font; cell.fill = header_fill
    row += 1
    for sheet, t1, t2only, total in sheet_row_counts:
        ws.cell(row=row, column=1, value=sheet)
        ws.cell(row=row, column=2, value=t1)
        ws.cell(row=row, column=3, value=t2only)
        ws.cell(row=row, column=4, value=total)
        row += 1

    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 70
    ws.column_dimensions["C"].width = 90
    ws.column_dimensions["D"].width = 14


def combine(input_dir: Path, output_file: Path) -> int:
    segments = load_segments()
    if not segments:
        print("No segments in config", file=sys.stderr)
        return 1

    output_file.parent.mkdir(parents=True, exist_ok=True)
    used: set[str] = set()
    sheet_row_counts: list[tuple[str, int, int, int]] = []

    # Sheet order: for each segment (alphabetical), emit all countries.
    # e.g. computer_specialists → DK, FI, NO, SE; then it_mail_order → ...
    seg_names = sorted(segments.keys())

    with pd.ExcelWriter(output_file, engine="openpyxl") as writer:
        # Placeholder so workbook isn't empty; Overview is inserted at index 0 after.
        pd.DataFrame({"_": [""]}).to_excel(writer, sheet_name="_tmp", index=False)

        for seg in seg_names:
            for country in COUNTRIES:
                df = build_segment_country_df(input_dir, country, seg)
                if df.empty:
                    continue
                sheet = sheet_name_for(f"{country}_{seg}", used)
                df.to_excel(writer, sheet_name=sheet, index=False)
                ws = writer.book[sheet]
                ws.freeze_panes = "A2"
                _autosize(ws, df)

                t1 = int((df["Tier"] == "Tier 1").sum()) if "Tier" in df.columns else 0
                t2only = int((df["Tier"] == "Tier 2").sum()) if "Tier" in df.columns else 0
                sheet_row_counts.append((sheet, t1, t2only, len(df)))
                print(f"  + {sheet}: {len(df)} rows (Tier 1={t1}, Tier 2 only={t2only})")

        wb = writer.book
        if "_tmp" in wb.sheetnames:
            del wb["_tmp"]
        write_overview(writer, segments, sheet_row_counts)

    print(f"\nWrote Overview + {len(sheet_row_counts)} data sheets to {output_file}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", type=Path, default=DEFAULT_INPUT,
                    help=f"Directory containing tier1/tier2 CSV files (default: {DEFAULT_INPUT})")
    ap.add_argument("--output", type=Path, default=DEFAULT_OUTPUT,
                    help=f"Output .xlsx path (default: {DEFAULT_OUTPUT})")
    args = ap.parse_args()
    return combine(args.input, args.output)


if __name__ == "__main__":
    sys.exit(main())
