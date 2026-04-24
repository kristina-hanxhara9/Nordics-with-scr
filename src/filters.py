from __future__ import annotations

from .models import Company, Tier


def _name_matches(name: str, keywords: list[str]) -> bool:
    haystack = name.lower()
    return any(kw.lower() in haystack for kw in keywords)


def _nace_matches(company_codes: list[str], target_codes: list[str]) -> bool:
    target = set(target_codes)
    return any(code in target for code in company_codes)


def classify(company: Company, segment_cfg: dict, country: str) -> Tier | None:
    """Classify a company into Tier 1, Tier 2, or None for the given segment.

    Tier 1: any NACE in primary∪secondary AND name matches a keyword.
            (Strict primary-only matching empties out tier1 in countries where
            national NACE variants don't line up with EU 4-digit codes — e.g.
            Norway rolls 47.41/47.42 into 47.400, so primary-only never fires.)
    Tier 2: any NACE in primary∪secondary OR name matches a keyword.
    Tier 1 rows are also Tier 2 rows (callers write both files).
    """
    primary = segment_cfg.get("primary_nace", []) or []
    secondary = segment_cfg.get("secondary_nace", []) or []
    keywords = (segment_cfg.get("keywords", {}) or {}).get(country, []) or []

    any_nace_hit = _nace_matches(company.all_nace(), primary + secondary)
    kw_hit = _name_matches(company.name, keywords) if keywords else False

    if any_nace_hit and kw_hit:
        return Tier.ONE
    if any_nace_hit or kw_hit:
        return Tier.TWO
    return None
