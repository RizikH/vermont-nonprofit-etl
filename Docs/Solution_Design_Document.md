# Solution Design Document

**Project:** Project 1 — Financial Data Pipeline
**Client:** Nonprofit Financial Health (ProPublica Nonprofit Explorer API)
**Engineer:** Rizik Haddad
**Last updated:** 2026-12-09

> Living document. Updated as the pipeline is built; the version submitted with the
> final project describes what was actually built, not what was planned.

## Build status

| Component | State |
| --- | --- |
| `src/utils.py` — config, logger, ledger, session, save | Complete |
| `src/ingest.py` — `load_done` | Complete |
| `src/ingest.py` — `pull_search_pages` | In progress |
| `src/ingest.py` — `read_eins`, `pull_organizations`, `write_manifest` | Not started |
| Full Bronze pull | Not run |
| Silver ERD | Draft 1 submitted 2026-12-03 |
| `02_bronzeToSilver.ipynb` | Not started |
| Gold design and ERD | Not started |
| SQL views and analysis | Not started |
| `05_analytics.ipynb` | Not started |
| Business calendar API | Not released by instructor |

---

# 1 — Data Summary

## 1.1 Source and endpoints

All data comes from one public API. A second source, the client's business calendar
API, is covered in 1.9.

| Item | Value |
| --- | --- |
| Base URL | `https://projects.propublica.org/nonprofits/api/v2` |
| Authentication | None. No key, no sign-in. |
| Method | GET only |
| Format | JSON |
| Rate limit | None published. We pause 0.3 s between calls by choice. |

Two endpoints are used.

**`/search.json`** — finds organizations. Parameters used: `state[id]` and `page`.
Returns 25 organizations per page. Pages are zero-indexed. A search is capped at
10,000 results overall, which Vermont sits comfortably under. The response echoes the
filters back (`selected_state`, `selected_ntee`) and carries its own pagination
bookkeeping (`total_results`, `num_pages`, `cur_page`, `page_offset`, `per_page`).

Requesting a page past the end returns HTTP 200 with an empty `organizations` list,
not an error. Paging therefore stops on `num_pages`, never on an exception.

**`/organizations/{ein}.json`** — returns one organization's full profile plus its
filing history. No parameters. This is the only endpoint that carries financial data;
search results contain none.

There is no way to list organizations with their financials in one call, so the pull
is necessarily two-stage: page the search for EINs, then call each EIN once.

## 1.2 Raw response structure

**Search response** — a dict of 12 keys. Eleven are envelope; `organizations` holds a
list of 25 dicts, each with 14 keys (`ein`, `strein`, `name`, `sub_name`, `city`,
`state`, `ntee_code`, `raw_ntee_code`, `subseccd`, `has_subseccd`, `have_filings`,
`have_extracts`, `have_pdfs`, `score`).

**Organization response** — a dict of 5 keys:

- `organization` — 35 fields of profile and IRS codes
- `filings_with_data` — list of filings that carry financial figures
- `filings_without_data` — list of filings that exist but carry none
- `data_source`, `api_version`

Across a 31-organization sample, `filings_with_data` held 207 distinct columns
between them. No single filing has anything near that: each IRS form type fills its
own subset (see 1.4).

## 1.3 Scope and volume

Scope is **all of Vermont**, every organization, every available filing year.

| | Count |
| --- | --- |
| Organizations | 7,958 |
| Search pages (25 per page) | 319 |
| API calls per full pull | 8,277 |
| Filings with financial data (projected) | ~57,500 |
| Filings without financial data (projected) | ~37,200 |
| Bronze size per pull | ~180 MB |
| Wall time per pull at 0.3 s pacing | ~70 minutes |

Projections scale a 31-organization sample (7.2 filings-with-data per organization,
4.7 without). They will be replaced with actual counts after the first full pull.

**Usable year range: 2011–2024.** Before 2011 filings exist but carry no financial
figures — the IRS digitised returns processed from roughly 2012 onward. In the sample,
2010 had 15 filings without data and 1 with; 2011 flips to 15 with and 1 without. A
handful of 2024–2025 filings are also without data, being filed but not yet processed.

## 1.4 Fields kept

Full field-level detail is in `Docs/Silver_Data_Dictionary.pdf`. Summary:

**From the organization profile (11 of 35 kept as core):** `ein`, `name`, `address`,
`city`, `state`, `zipcode`, `ntee_code`, `subsection_code`, `foundation_code`,
`ruling_date`, `accounting_period`.

Per the instructor's guidance that anything with value should be retained, the eleven
remaining IRS code fields (`asset_code`, `income_code`, `affiliation_code`,
`classification_codes`, `deductibility_code`, `organization_code`,
`exempt_organization_status_code`, `filing_requirement_code`,
`pf_filing_requirement_code`, `exemption_number`, `activity_codes`) are also carried
into Silver, as is `data_source` as a provenance flag and the IRS Business Master File
snapshot amounts, prefixed `bmf_` to prevent confusion with filing figures.

**Dropped, with reason:**

| Field(s) | Reason |
| --- | --- |
| `have_filings`, `have_extracts`, `have_pdfs` | Null on all 58 sample records |
| `sort_name` | Populated on 1 of 31 |
| `score`, `has_subseccd` | Single constant value; no information |
| `id` | Identical to `ein` on all 31 |
| `raw_ntee_code` | Identical to `ntee_code` on all 54 non-null |
| `tax_prd_yr` | Derivable from `tax_prd`; 0 disagreements in 224 filings |
| `pct_compnsatncurrofcr` | Constant per form type (`0.0` on all 990s, `-0.001` on all others). Carries no real value. |
| `careofname`, `sub_name` | Contain named individuals; no question requires them |

**From filings — the shared core.** Only 11 columns exist on all three form types, and
the four financial fields among them are populated on 100% of all 224 sample filings:
`totrevenue`, `totfuncexpns`, `totassetsend`, `totliabend`, plus `ein`, `tax_prd`,
`tax_prd_yr`, `formtype`, `pdf_url`, `updated`, and `pct_compnsatncurrofcr`.

**Form-specific columns** are retained in subtype tables (see 2.2) rather than a
single wide table where most cells would be empty by construction:

| Form type | Filings in sample | Columns it populates | Columns unique to it |
| --- | --- | --- | --- |
| 990 (`formtype` 0) | 128 | 68 | 45 |
| 990-EZ (`formtype` 1) | 56 | 47 | 24 |
| 990-PF (`formtype` 2) | 40 | 126 | 115 |

A further 12 columns are shared by the 990 and 990-EZ only; all are public-support-test
fields. The 990-PF shares nothing with either beyond the core 11.

## 1.5 Statistical summary of numerical fields

From the 31-organization sample: 224 filings with financial data.

| Field | Form | n | min | 25% | median | 75% | max | zeros | negatives |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `totrevenue` | 990 | 128 | -300,125 | 192,970 | 652,514 | 2,262,262 | 66,866,015 | 0 | 1 |
| `totrevenue` | 990-EZ | 56 | 1,082 | 61,779 | 90,352 | 108,823 | 176,224 | 0 | 0 |
| `totrevenue` | 990-PF | 40 | -254,213 | 7,164 | 13,452 | 39,816 | 556,413 | 0 | 2 |
| `totfuncexpns` | 990 | 128 | 361 | 145,467 | 829,428 | 2,223,604 | 77,910,071 | 0 | 0 |
| `totfuncexpns` | 990-EZ | 56 | 20,560 | 43,488 | 67,196 | 117,738 | 197,759 | 0 | 0 |
| `totfuncexpns` | 990-PF | 40 | 0 | 23,680 | 37,087 | 336,344 | 483,748 | 1 | 0 |
| `totassetsend` | 990 | 128 | 5,406 | 380,617 | 1,521,274 | 5,116,817 | 70,306,443 | 0 | 0 |
| `totassetsend` | 990-EZ | 56 | 226 | 49,485 | 141,080 | 320,394 | 715,498 | 0 | 0 |
| `totassetsend` | 990-PF | 40 | 1 | 201,980 | 347,062 | 11,999,474 | 16,079,936 | 0 | 0 |
| `totliabend` | 990 | 128 | 0 | 882 | 40,802 | 965,050 | 54,352,381 | 29 | 0 |
| `totliabend` | 990-EZ | 56 | 0 | 0 | 0 | 16,625 | 53,132 | 31 | 0 |
| `totliabend` | 990-PF | 40 | 0 | 1 | 1 | 7,187,122 | 7,995,637 | 2 | 0 |

Derived measures the client questions depend on:

| Measure | n | min | median | max |
| --- | --- | --- | --- | --- |
| Net assets (assets − liabilities) | 224 | -37,694 | 414,350 | 44,880,205 |
| Months of reserves | 223 | -12.9 | 44.0 | 40,904.2 |
| Surplus / deficit (revenue − expenses) | 224 | -20,278,160 | 2,572 | 36,350,735 |

**What the distributions tell us.** All four financial fields are heavily right-skewed
— the 990 median revenue is $652k against a maximum of $66.9M, all five largest
filings belonging to a single organization. Charts will need log scales or filtering
by size band, or one organization will flatten everything else to a line.

Negative revenue is real, not an error: a foundation can lose money on investments,
and one case is a one-month transitional tax period. Zero liabilities (62 of 224) is
also real. The 40,904-month reserves figure is a 990-PF with near-zero expenses and is
the clearest example of why the outlier policy in 1.6 matters.

## 1.6 Cleaning methodology

Seventeen data quirks were identified from the sample. Handling for each:

### Errors

API failures are handled at ingestion, not in cleaning. The HTTP session retries
429, 500, 502, 503 and 504 up to four times with exponential backoff, honouring any
`Retry-After` header. A call that still fails is written to the ledger with its real
status code and stops the run — a partial pull is never silently treated as complete.

### Nulls

| Issue | Measured | Handling |
| --- | --- | --- |
| `ntee_code` missing | 10 of 31 organizations (32%) | Mapped to `UNKNOWN`, which exists as a row in the category lookup so the foreign key holds |
| Organizations with no filings | 6 of 31 (19%) | Row retained. All views use `LEFT JOIN` so they are never silently dropped from counts |
| `pdf_url` missing | 19 of 224 filings (8%) | Stored as null |
| `accounting_period` missing | 1 of 31 | Recovered from the filing's own `tax_prd` month where possible |
| Profile fields missing | 3 organizations on a stale IRS extract | `data_source` carried as a quality flag so the pattern is visible rather than appearing random |
| `nonpfrea` nulls | 48 null, plus 4 empty strings and 8 whitespace-only, of 176 | Empty and whitespace-only strings normalised to null before any comparison |

**Zero, negative and null are kept distinct throughout.** 62 filings have genuinely
zero liabilities and 3 have negative revenue; conflating any of these with missing
would corrupt every derived measure.

### Duplicates

Zero duplicate `(ein, tax_prd)` pairs were found in 224 sample filings, and no period
appeared in both the with-data and without-data lists. The `(ein, tax_prd)` key
therefore holds. `updated` is carried as a tiebreaker: should an amended return appear
in the full pull, the row with the most recent `updated` wins.

Note that `(ein, tax_prd_yr)` is **not** unique — one sample organization filed twice
in 2011 (periods `201111` and `201112`) when changing its fiscal year. Keying on the
year rather than the period would silently lose a filing.

Bronze is append-only by design, so the same organization appears in every dated pull.
Silver reads one pull folder at a time (see 2.6), so this produces no duplication.

### Outliers

Outliers are **retained, not removed**. Every extreme value examined traced to real
circumstances: a large national charity headquartered in Vermont, a one-month
transitional tax period, a foundation with investment losses.

They are handled at presentation rather than in the data: log scales or size banding
in charts, medians alongside means in aggregates, and ratio measures guarded against
near-zero denominators (the 40,904-month reserves case). Any measure that could divide
by zero returns null rather than infinity.

One genuine artefact is corrected: 21 of 40 sample 990-PF filings report
`totliabend` as exactly `1`, which is a placeholder rather than one dollar of
liabilities — with it in place, assets minus liabilities disagrees with the form's own
reported net assets by exactly 1 on every affected row. These are normalised to 0,
after which all 40 reconcile.

### Standardisation

| Issue | Handling |
| --- | --- |
| EIN arrives as a number, dropping leading zeros (31 of 58 sample records affected) | Sourced from `strein` with the hyphen stripped; stored as `CHAR(9)` |
| `tax_prd` is a `YYYYMM` integer | Converted to the last calendar day of that month, as a `DATE` |
| `ruling_date` always has day `01` | Treated as year-and-month precision |
| Zero-padded and unpadded forms of the same code (`7` vs `07`) | Leading zeros stripped before comparison |
| Same measure under different names per form (`totcntrbgfts` / `totcntrbs` / `grscontrgifts`) | Coalesced into one Silver column. The pairs never co-occur in 224 filings, so this is unambiguous |
| Same measure typed differently per form (`unrelbusinccd` is `Y`/`N` text, `unrelbusincd` is `0`/`1`) | Normalised to boolean |
| `address` in uppercase, `name` and `city` in title case | Left as-is; cased on display only |
| ZIP+4 and 5-digit forms both present | Stored whole; first five used for grouping |

## 1.7 Silver quality standards

Each is checked after the Silver build; a failure stops the pipeline rather than
propagating to Gold.

1. Every organization row has a 9-character EIN matching `^[0-9]{9}$`.
2. `ein` is unique in `organization`.
3. `(ein, tax_prd)` is unique in `filing`.
4. Every `filing.ein` exists in `organization` — no orphan filings.
5. Every `tax_prd` is a valid date in the range 2000-01-01 to today.
6. Financial fields are integer or null — never string, never empty string.
7. Every `ntee_code` is either a code present in the category lookup or `UNKNOWN`.
8. Organization row count equals the manifest's EIN count for that pull.
9. The sum of `records` across the pull's ledger rows equals `total_results`.
10. Every row carries a non-null `pulled_at`.

## 1.8 Other sources

One additional source: **the client's business calendar API**, not yet released by the
instructor. It is required because Bastion Analytics does not run on a January–December
year, and questions involving fiscal periods cannot be answered correctly without it.

No other external data is needed. The three code-to-meaning lookups (NTEE category,
subsection, foundation type) are not available from the API in any form and will be
typed once from IRS documentation into small static files.

Codes observed in the sample, which the lookups must at minimum cover: subsection 3,
4, 5, 7, 92; foundation 0, 3, 4, 15, 16; NTEE letters A, B, C, E, M, N, O, P, T, W, X.

## 1.9 Business calendar join

**Match field:** `filing.tax_prd`, converted from its raw `YYYYMM` integer to the last
calendar day of that month, joined to `calendar_date` in the `/v1/days` endpoint.

Worked example: a filing with `tax_prd` `202406` becomes `2024-06-30`, which matches
one `/v1/days` row and yields that date's `fiscal_year` and `fiscal_quarter`.

**Calendar fields expected to be used:** `calendar_date` (join key), `fiscal_year`,
`fiscal_quarter`, `fiscal_period`, `fiscal_period_name`. `is_business_day`,
`is_holiday` and `holiday_name` will be ingested but are not expected to be needed —
a tax period end is a date in the calendar whether or not the office was open.

**Why this matters quantitatively:** only 52% of sample filings end in December. The
remainder end in June (25%), September, October, April, May and November. Assigning a
calendar year would misplace nearly half the data.

The calendar will be ingested by `01_Ingest.ipynb` like any other source, saved to
Bronze, and its API key held in `.env`.

---

# 2 — Proposed Solution

## 2.1 Architecture

```mermaid
flowchart TD
    API["ProPublica Nonprofit Explorer API<br/>search.json + organizations/{ein}.json"]
    CAL["Business Calendar API<br/>/v1/days, /v1/periods"]
    API -->|01_Ingest.ipynb| BRONZE
    CAL -->|01_Ingest.ipynb| BRONZE
    BRONZE["<b>Bronze</b> — local files<br/>raw JSON, one file per response<br/>dated pull folders, append-only"]
    BRONZE -->|02_bronzeToSilver.ipynb| SILVER
    SILVER["<b>Silver</b> — local files<br/>cleaned, typed, near-3NF<br/>organization, filing, subtypes, lookups, calendar"]
    SILVER -->|03_silverToGold.ipynb| GOLD
    GOLD["<b>Gold</b> — local files<br/>star schema: fact + dimensions"]
    GOLD -->|04_goldToSql.sql| SQL
    SQL["<b>SQL Server</b><br/>tables + lookup tables"]
    SQL --> VIEWS["3+ views<br/>one or more per client question"]
    VIEWS --> ANALYSIS["SQL analysis script<br/>answers the questions"]
    VIEWS --> CHARTS["05_analytics.ipynb<br/>charts, reads views only"]
```

Shared helpers live in `src/utils.py` (config, logging, ledger, HTTP session, atomic
file writes) and `src/ingest.py` (the pull steps). Notebooks orchestrate; modules
implement.

`05_analytics.ipynb` reads from the SQL views only — never from the Gold files
directly — so the charts exercise the same path an analyst would use.

## 2.2 Silver layer design

Draft 1 of the Silver ERD was submitted 2026-12-03 as `Docs/01_silverDiagram.dbml`.

**Model chosen: near-3NF.** The medallion pattern puts normalisation at Silver and
denormalisation at Gold. Silver is meant to be a trustworthy version of the source
that could support any downstream use, not only this brief's questions — so it mirrors
the source's structure rather than any particular question's shape.

**Core entities:**

| Table | Grain | Key |
| --- | --- | --- |
| `organization` | one nonprofit | `ein` |
| `filing` | one return, one organization, one period | `(ein, tax_prd)` |
| `ntee_category`, `subsection`, `foundation_type`, `form_type` | one code | the code |
| `calendar` | one date | `calendar_date` |

`organization` → `filing` is one-to-many. Organizations with zero filings are retained.

**Key choice.** `(ein, tax_prd)` is the natural key: one return per organization per
period, verified across 224 sample filings. Silver keeps the real key so the data
stays self-describing; Gold introduces surrogate keys.

**Known 3NF exception:** `zipcode` determines `city`, a transitive dependency. Left
unnormalised deliberately — a ZIP-to-city table adds a join and answers no question.

**Form-type subtypes.** Beyond the core 11 columns, each IRS form populates a
different set, and the 990-PF shares nothing with the other two. A single `filing`
table holding all 207 columns would be mostly empty by construction. Instead:

| Table | Holds | Projected rows |
| --- | --- | --- |
| `filing` | the shared core plus coalesced common measures | ~95,000 |
| `filing_990` | the 45 columns only the 990 populates | ~33,000 |
| `filing_990ez` | the 24 only the 990-EZ populates | ~14,000 |
| `filing_990pf` | the 115 only the 990-PF populates | ~10,000 |
| `filing_public_support` | the 12 shared by 990 and 990-EZ (public support test) | ~47,000 |

Each keyed on `(ein, tax_prd)` and referencing `filing`. This keeps every column the
API returns without producing a table nobody can read, and it is the normalised way to
model a thing that arrives in variants.

**Note:** the submitted draft 1 ERD shows the single-table form. The subtype split was
decided after submission and will appear in the final version.

## 2.3 Gold layer design

*Not yet designed. To be completed before `03_silverToGold.ipynb` is written.*

Intended shape: a star schema with `fact_filing` at the centre (one row per filing,
surrogate keys to dimensions, the financial measures and the derived measures the
questions need) surrounded by `dim_organization`, `dim_date`, `dim_form_type` and
`dim_category`. Lookup meanings are folded into the dimensions so an analyst reaches
any attribute in one join.

A clustered columnstore index on `fact_filing` is planned as the appropriate choice
for an analytical fact table. At roughly 95,000 rows no measurable performance
difference is expected, and this will be stated rather than claimed as a benefit.

## 2.4 Folder structure

```
Project_1/
├── config/config.toml          non-secret settings
├── .env                        secrets (gitignored)
├── src/
│   ├── utils.py                config, logger, ledger, session, atomic writes
│   └── ingest.py               pull steps
├── 01_Ingest.ipynb
├── 02_bronzeToSilver.ipynb
├── 03_silverToGold.ipynb
├── 04_goldToSql.sql
├── 05_analytics.ipynb
├── Bronze/
│   ├── sample/                 exploration pull, 2026-12-01
│   └── propublica/
│       └── 2026-12-09/         one folder per pull, never overwritten
│           ├── search/         page_000.json … page_318.json
│           ├── orgs/           org_030219309.json …
│           └── manifest.json   what this pull did, and whether it completed
├── Silver/
├── Gold/
├── logs/
│   ├── ingest_2026-12-09.log   human-readable run narrative
│   └── ledger.jsonl            one row per API call, append-only
└── Docs/
    ├── Solution_Design_Document.md
    ├── 01_silverDiagram.dbml
    └── Silver_Data_Dictionary.pdf
```

Source, endpoint and ingestion date are all readable from the Bronze path, as required.

## 2.5 Repeated pulls

Each run of `01_Ingest.ipynb` writes to `Bronze/propublica/<pull date>/`. A run never
writes into an earlier pull's folder, so a previous pull cannot be overwritten or
partially modified. Each dated folder is a complete snapshot of the source as of that
date.

Three mechanisms make a pull safe to interrupt and resume:

**Atomic writes.** Every response is written to `<name>.json.tmp` and then renamed.
Renaming is atomic, so a file either does not exist or is complete — never truncated.

**The ledger.** Every API call appends one JSON line to `logs/ledger.jsonl` recording
timestamp, kind, run date, item, HTTP status, and record count (or error text). It is
append-only; a crash loses at most the final line.

**Resume.** Before looping, each pull step reads the ledger and builds the set of items
already completed *in this run*, and skips them. The `run` field scopes this: without
it, a completed earlier pull would make a new, empty folder appear finished.
`RESUME_DATE` in the notebook pins a run to an earlier date so an interrupted pull is
resumed into its original folder rather than started fresh.

**Completeness.** `manifest.json` records what the pull attempted and achieved. Silver
reads a named pull folder and refuses to run if its manifest reports an incomplete
pull. Each Silver build therefore draws from exactly one snapshot — never a mixture of
two dates.

## 2.6 Audit logging

The brief requires a transformation log recording, for every operation: timestamp,
input file or table, output file or table, a description of the action, and who
performed it. API calls must record what was requested and how many records returned.

**Current state.** `logs/ledger.jsonl` covers the API-call half: timestamp, what was
requested (kind and item), HTTP status, record count. It does not yet carry the
operator, and no transformation log exists for the Silver, Gold or SQL-load stages.

**Planned.** Extend the ledger schema with `actor` (from `cfg["run"]["performed_by"]`,
which is already present in the config and currently unused), `input` and `output`
paths, and `action`. The same `ledger()` helper serves all four stages, producing one
append-only log across the whole pipeline. Bronze records every run, as the brief
requires, including re-runs.

## 2.7 Idempotency

Bronze is append-only: each run adds a dated pull. Every stage after it replaces what
it wrote previously rather than appending, so running any notebook twice leaves the
same result. This will be verified by running each notebook twice and comparing row
counts, as the brief directs.

Database portability is maintained by using SQLAlchemy with a single connection URL
held in `.env`, and standard SQL, so retargeting from SQL Server to PostgreSQL is a
configuration change.

---

# 3 — Use Case

## 3.1 Client questions

*To be completed — the brief's nine questions need transcribing here verbatim.*

## 3.2 Questions to be answered

The Gold layer and views must answer at least four. Selection and the view that
answers each: *pending 3.1*.

Scope supports real comparison on all axes the brief asks for: across time (14 years),
across places (Vermont's towns), and across organizations (7,958, spanning three IRS
form types and eleven NTEE categories).

---

## Change log

| Date | Change |
| --- | --- |
| 2026-12-09 | First version. |
