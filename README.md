# Nordic Business Register Scraper

Pulls company lists from the four Nordic national business registers, filters
them to four target segments, and combines everything into a single
`output/nordics_combined.xlsx` with one sheet per country+segment plus an
Overview tab.

Segments (configurable in [`config/segments.yaml`](config/segments.yaml)):

- IT mail order
- Opticians
- Computer specialists
- Kitchen specialists

Iceland is out of scope (no free bulk register API).

## Sources

| Country | Register | Access |
|---------|----------|--------|
| DK | CVR via Datafordeler FileDownloads | Free API key (self-service at [datafordeler.dk](https://datafordeler.dk/)), IP-whitelist required. Falls back to `cvrapi.dk` keyword probing if no creds set. |
| SE | SCB + Bolagsverket bulk `.txt` | Free download, no account. Put files in `data/`. |
| NO | Brønnøysundregistrene | `data.brreg.no` open JSON, no auth. |
| FI | PRH Avoindata (YTJ) | `avoindata.prh.fi` open JSON, no auth. |

All government data; no paid APIs.

## Quick start

```bash
git clone <this-repo>
cd nordics

python -m venv .venv
source .venv/bin/activate           # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env                # then edit .env

./run_all.sh                        # macOS / Linux / Git Bash

# Windows (PowerShell):
.\run_all.ps1
# or just double-click run_all.bat in Explorer
```

Open `output/nordics_combined.xlsx`.

> **Windows note:** `.sh` scripts don't run in CMD or PowerShell. Use
> `run_all.ps1` or `run_all.bat`, or open "Git Bash" from the repo folder
> and run `./run_all.sh`. If PowerShell says "running scripts is disabled
> on this system", run once: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

## One-time setup

### 1. Denmark — Datafordeler API key (~5 min, free)

1. Create a free account at <https://datafordeler.dk/>.
2. In **Selvbetjening → Administration → IT-systemer**, click **Opret IT-system**.
3. On the IT-system page, create an **API-nøgle** (API key). Copy both the
   IT-system *username* and the generated *API key* into `.env` as
   `DK_DATAFORDELER_USER` and `DK_DATAFORDELER_API_KEY`.
4. Under **IP-adresser** on the same IT-system, add your current **public IP**.
   Find it at <https://api.ipify.org> or (Windows PowerShell)
   `(Invoke-WebRequest -UseBasicParsing ifconfig.me/ip).Content`.
   (Your LAN address from `ipconfig` won't work — it must be the public IP.)
5. Under **Dataoversigt → Det Centrale Virksomhedsregister (CVR) → CVR
   Fildownload**, subscribe to these 8 entities:
   `Virksomhed, Navn, Branche, Virksomhedsform, Beliggenhedsadresse,
   Telefonnummer, E-mailadresse, Beskæftigelse`.

The first DK run will download the latest bulk files from Datafordeler into
`data/cvr/` (cached; reused on subsequent runs).

If you skip this setup, DK falls back to `cvrapi.dk` — keyword probing only,
hits a daily quota, returns only a handful of brands per segment.

### 2. Sweden — bulk files (~2 min, free)

Download both from
<https://bolagsverket.se/apierochoppnadata/nedladdningsbarafiler.2517.html>:

- `scb_bulkfil.zip` — SNI codes + address
- `bolagsverket_bulkfil.zip` — legal form + `verksamhetsbeskrivning`

Unzip each and drop the resulting `.txt` files into `./data/`. Exact
filenames may include a timestamp (e.g. `scb_bulkfil_JE_20260420T...txt`);
the runner globs `data/scb_bulkfil*.txt` and `data/bolagsverket_bulkfil*.txt`.

### 3. Norway, Finland — nothing to set up

Both registers are fully open.

## Usage

```bash
./run_all.sh                                       # everything + combine

# or individually:
python -m src.main --country NO                    # one country
python -m src.main --country FI --segment opticians # one segment
python src/combine_to_xlsx.py                      # rebuild xlsx from existing CSVs
```

Per-country+segment CSVs land in `output/<country>_<segment>_tier{1,2}.csv`.
The combined xlsx merges them into one sheet per country+segment with a
leading `Tier` column.

## Tiering

- **Tier 1** — primary NACE matches the segment's `primary_nace` **and** the
  registered name contains at least one segment keyword. Small, high precision.
- **Tier 2** — any NACE overlap **or** name-keyword hit. Larger, for manual
  review. Tier 1 rows are always included in Tier 2.

## Output columns (31)

Identity: `country, reg_no, name, source_url`  ·  Classification:
`nace_primary(+desc), nace_secondary(+desc)`  ·  Legal: `legal_form(+desc)`  ·
Address: `address, postcode, city, municipality, country_code`  ·  Contact:
`website, email, phone`  ·  Business: `employees, share_capital,
registration_date, foundation_date, dissolution_date, last_annual_accounts`
·  Status: `status, status_detail, vat_registered, in_bankruptcy,
under_liquidation`  ·  Description: `activity_description`.

Contact fields (`website`, `email`, `phone`) are populated where the source
publishes them: NO has website; DK has email/phone (Datafordeler) or
email/phone (cvrapi.dk fallback); FI and SE registers do **not** publish
contact info through the free government APIs — those columns stay empty
unless you add a paid enrichment source.

## Configuration

Segment NACE codes and per-country keyword lists:
[`config/segments.yaml`](config/segments.yaml). No code change needed.

## Layout

```
src/
  main.py                         # CLI entry
  combine_to_xlsx.py              # build nordics_combined.xlsx
  filters.py                      # tier classifier
  models.py                       # Company dataclass
  writers.py                      # CSV columns
  sources/
    norway_brreg.py
    finland_prh.py
    sweden_bulk.py
    denmark_cvrapi.py             # fallback, keyword-based
    denmark_datafordeler.py       # preferred, bulk-based
config/segments.yaml
run_all.sh
```

## Out of scope

- Iceland (no free bulk register API).
- Turnover / B2B vs B2C distinction — not in any of these registers.
- Cross-border deduplication.
- Scheduled re-runs.
