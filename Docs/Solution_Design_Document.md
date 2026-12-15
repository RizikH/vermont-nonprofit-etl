# Solution Design Document

**Project:** Project 1: Financial Data Pipeline
**Client:** Nonprofit Financial Health (ProPublica Nonprofit Explorer API)
**Engineer:** Rizik Haddad
**Last updated:** 2026-12-14

> Living document. Updated as the pipeline is built; the version submitted with the
> final project describes what was actually built, not what was planned.

## Build status

| Component | State |
| --- | --- |
| `src/utils.py`: config, logger, ledger, session, save | Complete |
| `src/ingest.py`: `load_done` | Complete |
| `src/ingest.py`: `pull_search_pages` | Complete, run 2026-12-10 |
| `src/ingest.py`: `read_eins`, `pull_organizations`, `write_manifest` | Complete, run 2026-12-10 |
| Business calendar ingestion | Complete, run 2026-12-10 |
| Bronze: search pages | 319 of 319 saved, 2026-12-10 |
| Bronze: organizations | 7,957 of 7,957 saved, 2026-12-10 |
| Silver ERD | Draft 1 submitted 2026-12-03 |
| `02a_bronzeToSilver.ipynb` | Built and run 2026-12-12 |
| `02b_calendarToSilver.ipynb` | Built and run 2026-12-12 |
| Silver model decision | One wide `filing` table, 2026-12-11 (2.2) |
| Gold design and ERD | Designed 2026-12-14 (2.3), diagram in `Docs/02_goldDiagram.png` |
| `03_silverToGold.ipynb` | Built and run 2026-12-14 |
| `04_goldToSql.sql`: tables, columnstore index, four views | Built and run 2026-12-14 (2.8) |
| `04_goldToSql.ipynb`: loads Gold into SQL Server | Built and run 2026-12-14 |
| `05_analytics.ipynb` | Built 2026-12-14, five charts |
| SQL lookup tables | Not started |
| SQL analysis script | Not started |

---

# 1. Data Summary

## 1.1 Sources

Two sources. One public API for the nonprofit data, one supplied file for the client's
business calendar.

### ProPublica Nonprofit Explorer API

| Item | Value |
| --- | --- |
| Base URL | `https://projects.propublica.org/nonprofits/api/v2` |
| Authentication | None. No key, no sign-in. |
| Method | GET only |
| Format | JSON |
| Rate limit | None published. We pause 0.3 s between calls by choice. |

**`/search.json`**: finds organizations. Parameters used: `state[id]` and `page`.
Returns 25 organizations per page, zero-indexed, with a hard cap of 10,000 results per
search. The response echoes its filters back and carries its own pagination
bookkeeping (`total_results`, `num_pages`, `cur_page`, `page_offset`, `per_page`).

Requesting a page past the end returns HTTP 200 with an empty `organizations` list,
not an error. Paging therefore stops on `num_pages`, never on an exception.

**`/organizations/{ein}.json`**: one organization's profile plus its filing history.
No parameters. This is the only endpoint carrying financial data; search results have
none, and the search response cannot tell you whether an organization has filed at all
(`have_filings` is null on every record). The pull is therefore necessarily two-stage.

### Business calendar

Supplied as a single CSV file, `business_calendar_from_hr.csv` (1.4 MB, 24 columns,
10,233 lines), rather than through an API. No authentication and no paging, but it
arrives uncleaned and needs substantially more work than an API response would. See
1.6.

## 1.2 Raw response structure

**Search response**: a dict of 12 keys. Eleven are envelope; `organizations` holds a
list of 25 dicts, each with 14 keys (`ein`, `strein`, `name`, `sub_name`, `city`,
`state`, `ntee_code`, `raw_ntee_code`, `subseccd`, `has_subseccd`, `have_filings`,
`have_extracts`, `have_pdfs`, `score`).

**Organization response**: a dict of 5 keys:

- `organization`: 35 fields of profile and IRS codes
- `filings_with_data`: filings carrying financial figures
- `filings_without_data`: filings that exist but carry none
- `data_source`, `api_version`

Across all 35,066 filings with data, `filings_with_data` holds 207 distinct columns
between them, exactly the figure first measured on a 31-organization sample. No
single filing has anything near that: each IRS form type fills its own subset (see
1.4).

**Calendar CSV**: one row per calendar date, 24 columns, covering 2000-07-01 to
2028-06-30. Columns group into the date itself, where it falls in the client's fiscal
year, whether the business is open, business-day counting, period/quarter/year-end
markers, and the month-end close.

## 1.3 Scope and volume

Scope is **all of Vermont**, every organization, every available filing year.

| | Count |
| --- | --- |
| Organizations reported by the API | 7,958 |
| Organizations actually obtained | 7,957, see 1.10 |
| Search pages (25 per page) | 319 |
| API calls per full pull | 8,277 |
| Filings with financial data | 35,066 |
| Filings without financial data | 22,392 |
| Calendar rows (after cleaning) | 10,224 |
| Bronze size per pull | 87 MB |
| Wall time per full pull | 54 minutes |

The full pull completed on 2026-12-10: 319 of 319 search pages and 7,957 of 7,957
organizations, every call returning HTTP 200, no retries and no 404s. The search half
took 2 minutes 29 seconds; the organization half took 51 minutes 30 seconds at 0.389 s
per call. Files on disk match the ledger's successful EINs exactly, and re-running the
search skipped all 319 pages without a single API call, confirming the resume works.

**Over half of Vermont's nonprofits have no financial data at all.**

| | Organizations | Share |
| --- | --- | --- |
| At least one filing with financial data | 3,755 | 47.2% |
| No filing with financial data | 4,202 | 52.8% |
| No filing of any kind | 3,711 | 46.6% |

This is the most consequential fact about the dataset. Every one of the client's
questions depends on financial figures, so the answerable population is 3,755
organizations, not 7,958, and that gap is itself a finding worth reporting rather
than a hole to hide. Filings with data average 4.41 per organization (max 17); filings
without data average 2.81 (max 24).

**The projections this section previously carried were badly wrong, and the brief was
right.** They scaled a 31-organization sample to ~57,500 filings with data; the true
figure is 35,066. Two biases compounded: the 20-organization smoke test drew the lowest
EINs, which are the oldest and best-established organizations, and 31 organizations was
far too few to see the long tail of tiny charities that never file. The brief's own
estimate of ~32,000, from a 90-organization sample averaging 4 filings each, proved
close.

**Form type**, across the 35,066 filings with financial data:

| Form | Filings | Share |
| --- | --- | --- |
| 990 | 20,108 | 57.3% |
| 990-EZ | 11,670 | 33.3% |
| 990-PF | 3,288 | 9.4% |

**Year range: 2003–2025; usable range 2011–2024.** Filings exist from 2003 but are
negligible before 2011 (1 in 2003, 11 in 2008, 26 in 2009, 209 in 2010), then jump
to 2,047 in 2011 as IRS digitisation takes effect. Volume holds steady between roughly
2,250 and 2,700 a year through 2024, then falls to 439 in 2025: returns filed but not
yet processed. Analysis bounds on 2011–2024 and treats 2025 as incomplete.

## 1.4 Fields kept

Full field-level detail is in `Docs/Silver_Data_Dictionary.pdf`. Summary:

**From the organization profile (11 of 35 as core):** `ein`, `name`, `address`,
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
| `have_extracts`, `have_pdfs` | Null on 7,955 of 7,957 organizations, `true` on 2. Effectively empty |
| `have_filings` | A search-payload field; absent from the organization detail entirely |
| `sort_name` | Populated on 1,589 of 7,957 (20%); `name` is present on all |
| `score` | Single constant value (`1.0` on all 7,958 search rows); no information |
| `has_subseccd` | Not constant (`true` on 7,932, `false` on 26) but fully derivable from whether `subseccd` is present; redundant rather than empty |
| `id` | Identical to `ein` on all 7,957 organizations |
| `raw_ntee_code` | A search-payload field, not present in the organization detail. Identical to `ntee_code` on all 5,620 non-null search rows |
| `tax_prd_yr` | Derivable from `tax_prd`; 0 disagreements across all 35,066 filings |
| `pct_compnsatncurrofcr` | Constant per form type across all 35,066 filings (`0.0` on all 20,108 990s, `-0.001` on all 11,670 990-EZs and all 3,288 990-PFs). Carries no real value. See the note under Q5 in section 3. |
| `careofname`, `sub_name` | Contain named individuals; no question requires them |

**From filings, the shared core.** Only 11 columns exist on all three form types, and
the four financial fields among them are populated on 100% of all 35,066 filings with
data, not one null between them:
`totrevenue`, `totfuncexpns`, `totassetsend`, `totliabend`, plus `ein`, `tax_prd`,
`tax_prd_yr`, `formtype`, `pdf_url`, `updated` and `pct_compnsatncurrofcr`.

**Form-specific columns** are all retained, in the single wide `filing` table (2.2).
Counts below are from the full 2026-12-10 pull:

| Form type | Filings | Columns it populates | Columns unique to it |
| --- | --- | --- | --- |
| 990 (`formtype` 0) | 20,108 | 67 | 44 |
| 990-EZ (`formtype` 1) | 11,670 | 47 | 24 |
| 990-PF (`formtype` 2) | 3,288 | 126 | 115 |

A further 12 columns are shared by the 990 and 990-EZ only; all are public-support-test
fields. The 990-PF shares nothing with either beyond the core 11. A `filing` row
therefore leaves the other form types' columns null by construction, which is the
sparseness 2.2 accepts and the reason any query reading a form-specific column must
filter on `formtype` first.

**From the calendar**, all 24 columns are kept. The file is small and every column is
meaningful; the questions use `calendar_date`, `fiscal_year`, `fiscal_quarter`,
`fiscal_period` and `fiscal_period_name`.

## 1.5 Statistical summary of numerical fields

Computed on the full 2026-12-10 pull: **35,066 filings with financial data.** These
figures replace a 31-organization, 224-filing sample that proved unrepresentative; the
comparison is kept below because it bears on how much any sample of this source can be
trusted.

| Field | Form | n | min | 25% | median | 75% | max | zeros | negatives |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `totrevenue` | 990 | 20,108 | -3,487,543 | 206,825 | 432,486 | 1,316,122 | 2,367,257,223 | 131 | 78 |
| `totrevenue` | 990-EZ | 11,670 | -212,717 | 29,498 | 63,290 | 104,600 | 952,565 | 329 | 24 |
| `totrevenue` | 990-PF | 3,288 | -2,649,789 | 7,842 | 46,863 | 205,546 | 73,456,807 | 17 | 66 |
| `totfuncexpns` | 990 | 20,108 | -1,036,453 | 183,902 | 396,514 | 1,184,077 | 2,269,779,876 | 137 | 6 |
| `totfuncexpns` | 990-EZ | 11,670 | -1,829 | 25,936 | 58,228 | 98,906 | 1,104,155 | 313 | 2 |
| `totfuncexpns` | 990-PF | 3,288 | 0 | 11,368 | 53,862 | 205,594 | 9,812,674 | 142 | 0 |
| `totassetsend` | 990 | 20,108 | -89,255 | 253,935 | 749,054 | 2,353,214 | 2,218,100,975 | 131 | 14 |
| `totassetsend` | 990-EZ | 11,670 | -56,805 | 19,335 | 58,172 | 148,652 | 747,832 | 69 | 25 |
| `totassetsend` | 990-PF | 3,288 | 0 | 86,808 | 484,645 | 2,072,268 | 104,480,695 | 2 | 0 |
| `totliabend` | 990 | 20,108 | -22,264 | 2,377 | 45,866 | 359,948 | 1,084,719,839 | 3,450 | 57 |
| `totliabend` | 990-EZ | 11,670 | -34,471 | 0 | 0 | 2,254 | 1,324,204 | 7,254 | 22 |
| `totliabend` | 990-PF | 3,288 | -1,368 | 1 | 1 | 1 | 16,931,807 | 718 | 4 |

Derived measures the client questions depend on:

| Measure | n | min | median | max |
| --- | --- | --- | --- | --- |
| Net assets (assets − liabilities) | 35,066 | -32,942,012 | 228,075 | 1,706,439,652 |
| Months of reserves | 34,474 | -178,329.2 | 15.2 | 311,169.7 |
| Surplus / deficit (revenue − expenses) | 35,066 | -20,278,160 | 4,386 | 170,233,063 |

592 filings report zero total expenses, so no reserves figure can be computed for them;
the measure returns null rather than dividing by zero. 1,254 filings (3.6%) report
negative net assets.

**What the distributions tell us.** All four financial fields are heavily right-skewed.
The 990 median revenue is $432k against a maximum of $2.37 billion, a factor of
5,500. Charts will need log scales or filtering by size band, or a handful of large
organizations will flatten everything else to a line. Medians are reported alongside
means throughout for the same reason.

**How far off the sample was.** Worth recording, because it is the second time in this
document that a small sample of this source misled badly (see 1.3):

| | 31-org sample | Full pull |
| --- | --- | --- |
| 990 median revenue | $652,514 | $432,486 |
| 990 maximum revenue | $66.9M | $2.37bn |
| 990 zero-revenue filings | 0 | 131 |
| 990 negative-revenue filings | 1 | 78 |
| Median months of reserves | 44.0 | 15.2 |

A small sample of a heavily skewed distribution understates the tail, the floor and the
frequency of edge cases all at once. The median months-of-reserves figure was out by a
factor of three, which would have made any "financial health" threshold drawn from it
meaningless.

Negative values are real, not errors: foundations lose money on investments, and
one-month transitional tax periods produce tiny or negative figures. Zero liabilities is
common and genuine: 7,254 of 11,670 990-EZ filings report none. The 311,170-month
reserves figure is a 990-PF with near-zero expenses and is the clearest example of why
the outlier policy in 1.6 matters.

## 1.6 Cleaning methodology

### Errors

API failures are handled at ingestion, not in cleaning. The HTTP session retries 429,
500, 502, 503 and 504 up to four times with exponential backoff, honouring any
`Retry-After` header. A call that still fails is written to the ledger with its real
status code and stops the run. A partial pull is never silently treated as complete.

### Nulls

| Issue | Measured | Handling |
| --- | --- | --- |
| `ntee_code` missing | 2,337 of 7,957 organizations (29.4%) | Mapped to `UNKNOWN`, which exists as a row in the category lookup so the foreign key holds |
| Organizations with no filings at all | 3,711 of 7,957 (46.6%) | Row retained. All views use `LEFT JOIN` so they are never silently dropped from counts |
| Organizations with no *financial* filing | 4,202 of 7,957 (52.8%) | Row retained for the same reason. This is the dataset's defining characteristic, not an edge case, see 1.3 |
| `pdf_url` null or empty | 3,129 of 35,066 filings (8.9%) | Stored as null. The column exists on every filing; the value is often absent |
| `accounting_period` missing | 138 of 7,957 (1.7%) | Recovered from the filing's own `tax_prd` month where possible |
| Profile fields missing | 3 organizations on a stale IRS extract | `data_source` carried as a quality flag so the pattern is visible rather than appearing random |
| `nonpfrea` nulls | 877 null, plus 1,048 empty strings and 1,140 whitespace-only, of 31,778 (9.6% absent in total) | Empty and whitespace-only strings normalised to null before any comparison. Despite the name, the field appears on 990 and 990-EZ filings, never on the 990-PF |

**Zero, negative and null are kept distinct throughout.** 62 filings have genuinely
zero liabilities and 3 have negative revenue; conflating any of these with missing
would corrupt every derived measure.

### Duplicates

**`(ein, tax_prd)` is not unique, and the full pull is what proved it.** The
31-organization sample contained no duplicate pairs, so this document previously stated
that the key held. Across all 35,066 filings with financial data there is exactly one
collision: EIN `453796556`, period `201412`, which filed **both** a 990-PF and a 990-EZ
for the same period, two separate documents with two `pdf_url` values, both reporting
zero revenue. Most likely a misfiling followed by a refiling under the correct form.

**The key is `(ein, tax_prd, formtype)`**, verified unique across all 35,066 rows. One
counterexample in 35,066 is enough: a key that holds 99.997% of the time is not a key,
and the load would fail on insert the first time it met that organization. `updated` is
carried as a tiebreaker for amended returns.

`(ein, tax_prd_yr)` is **not** unique either, and far less so than the sample suggested:
34,981 distinct pairs across 35,066 filings, so 85 organization-years carry more than
one filing: fiscal-year changes producing two short periods inside one calendar year.
Keying on the year rather than the period would silently lose 85 filings.

Bronze is append-only by design, so the same organization appears in every dated pull.
Silver reads one pull folder at a time (see 2.5), so this produces no duplication.

**Organization names are not unique, and are not close to unique.** The 2026-12-10
pull contains four separate organizations all named exactly "Protestant Episcopal
Church In The United States Of America", individual parishes filing under their
denomination's name, sitting consecutively in the name-sorted search results. The
same pattern will hold for PTAs, fire departments, historical societies and granges.

The EIN is the only identifier. Any view that groups or joins on `name` would
silently merge separate charities into one, and the result would look plausible.

### Outliers

Outliers are **retained, not removed**. Every extreme value examined traced to real
circumstances: a large national charity headquartered in Vermont, a one-month
transitional tax period, a foundation with investment losses.

They are handled at presentation rather than in the data: log scales or size banding
in charts, medians alongside means in aggregates, and ratio measures guarded against
near-zero denominators (the 311,170-month reserves case). Any measure that could divide
by zero returns null rather than infinity. 592 filings report zero total expenses and
so carry no reserves figure at all.

One genuine artefact is corrected, and it is much larger than the sample implied:
**1,861 of 3,288 990-PF filings (56.6%) report `totliabend` as exactly `1`**, a
placeholder rather than one dollar of liabilities. The median and the 75th percentile of
that column for that form are both literally `1`, which is how obvious it becomes at
full scale. With it in place, assets minus liabilities disagrees with the form's own
reported net assets by exactly 1 on every affected row. A further 15 of 20,108 990
filings and 14 of 11,670 990-EZ filings carry the same value. All are normalised to 0.

### Standardisation: API data

| Issue | Handling |
| --- | --- |
| EIN arrives as a number, dropping leading zeros (31 of 58 sample records affected) | Sourced from `strein` with the hyphen stripped; stored as `CHAR(9)` |
| `tax_prd` is a `YYYYMM` integer | Converted to the last calendar day of that month, as a `DATE` |
| `ruling_date` always has day `01` | Treated as year-and-month precision |
| Zero-padded and unpadded forms of the same code (`7` vs `07`) | Leading zeros stripped before comparison |
| Same measure under different names per form (`totcntrbgfts` / `totcntrbs` / `grscontrgifts`) | Coalesced into one Silver column. Verified unambiguous on all 35,066 filings: each form type uses exactly one of the three names and never a second: 990 uses `totcntrbgfts` (20,108), 990-EZ uses `totcntrbs` (11,670), 990-PF uses `grscontrgifts` (3,288), with zero co-occurrences |
| Same measure typed differently per form (`unrelbusinccd` is `Y`/`N` text, `unrelbusincd` is `0`/`1`) | Normalised to boolean |
| `address` in uppercase, `name` and `city` in title case | Left as-is; cased on display only |
| ZIP+4 and 5-digit forms both present | Stored whole; first five used for grouping |

### Cleaning the business calendar

The calendar file needs more work than the API data. Every issue below was measured in
the supplied file.

**Encoding: the file begins with a UTF-8 byte-order mark**, bytes `EF BB BF`, confirmed
on the copy in Bronze. Read it with `encoding="utf-8-sig"`, which strips the mark; plain
`"utf-8"` leaves it attached to the first header, so `calendar_date` arrives as
`\ufeffcalendar_date` and every lookup of that column raises `KeyError` on a column that
is plainly visible in the output. Bronze keeps the mark, because Bronze is what arrived.
Stripping it is Silver's job.

**Structural rows to discard: 4 of 10,232:**

| Line | Content |
| --- | --- |
| 3838, 10232 | Entirely blank rows |
| 5481 | The header row repeated in the middle of the file |
| 10233 | A footer note: `Last updated 6/12/2024 by Finance Ops - please do not edit` |

Rows are therefore identified by whether `calendar_date` parses as a date, not by
position. A naive `read_csv` would turn every column to text because of these rows.

**Header:** `holiday_name ` carries a trailing space. All headers are stripped.

**Five date formats in `calendar_date`:**

| Format | Rows | Example |
| --- | --- | --- |
| `YYYY-MM-DD` | 10,195 | `2000-07-01` |
| `M/D/YYYY` | 31 | `3/1/2023` |
| `YYYY/MM/DD` | 1 | `2018/02/12` |
| `YYYYMMDD` | 1 | `20260801` |

`previous_business_day` and `next_business_day` additionally contain `M/D/YYYY` (24
rows) and one `DD-Mon-YYYY` (`15-Dec-2023`). All three columns are parsed against the
full set of formats rather than one.

**Coverage after parsing all formats:** 2000-07-01 to 2028-06-30, which is 10,227
expected days. **Three dates are genuinely absent** and no format change recovers
them: `2019-08-15`, `2021-03-13`, `2025-06-02`. Any filing whose period end falls on
one of these would fail to join. None do in the sample, since all three are mid-month, but
the Silver check in 1.7 verifies that no filing is orphaned by the join.

**Four duplicate dates:** `2018-04-02`, `2020-12-31`, `2023-11-23`, `2026-01-15`.
Three pairs are byte-identical. The fourth differs only by a trailing space in
`day_of_week`, so after whitespace trimming all four are exact duplicates and
deduplication is lossless.

**Seven boolean columns, ten spellings between them:**

| Column | Values present |
| --- | --- |
| `is_weekend` | `true` 2911, `false` 7283, `TRUE` 8, `FALSE` 23, `Yes` 1, `No` 1 |
| `is_holiday` | `false` 9901, `true` 293, `FALSE` 31, `No` 1, `Y` 1 |
| `is_business_day` | `true` 6990, `false` 3204, `TRUE` 23, `FALSE` 8, `Y` 1, `N` 1 |
| `is_last_business_day_of_period` | `false` 9859, `true` 335, `FALSE` 30, `TRUE` 1, `N` 1, `1` 1 |
| `is_last_business_day_of_quarter` | `false` 10083, `true` 111, `FALSE` 30, `TRUE` 1, `1` 1, `0` 1 |
| `is_last_business_day_of_fiscal_year` | `false` 10167, `true` 27, `FALSE` 31, `Yes` 1, `0` 1 |
| `is_close_deadline` | `false` 9861, `true` 333, `FALSE` 30, `TRUE` 1, `Yes` 1, `No` 1 |

All are mapped to real booleans through one case-insensitive lookup covering
`true/false`, `yes/no`, `y/n` and `1/0`. Anything outside that set raises rather than
silently becoming false.

**`day_of_week`: 15 spellings for 7 days:** `Thursday` and `thursday` and `WEDNESDAY`
and `Fri` and `Tues` and `Wed`, plus one blank and one with a trailing space.
Normalised by trimming, title-casing and expanding the three abbreviations. This column
is also fully derivable from `calendar_date`, so the parsed date is treated as
authoritative and the column recomputed, which fixes the blank for free.

**`holiday_name`: 38 distinct values for roughly 12 holidays.** The variation is of
four kinds:

- **Misspellings:** `Chirstmas Day`, `Indepedence Day`, `Juneteeth`, `Memorial Dya`, `Thanksgving Day`
- **Case:** `GOOD FRIDAY`, `labor day`
- **Abbreviation and alternate naming:** `MLK Day` for `Martin Luther King Jr. Day`, `July 4th` for `Independence Day`, `Christmas` for `Christmas Day`, `Labour Day` for `Labor Day`
- **Punctuation and spacing:** `Presidents Day` / `Presidents' Day` / `Presidents’ Day` (curly apostrophe), `Day after  Thanksgiving` and `Memorial  Day` with double spaces

Plus two fake nulls: `N/A` (2 rows) and `none` (3 rows), which become real nulls.

Normalised through an explicit mapping to a canonical name per holiday, with
`(observed)` preserved as a distinct value since it marks a different date from the
holiday itself. Two genuine one-off entries are kept as they are:
`Closed - Hurricane Sandy` and `Closed - Carter day of mourning`.

**`-` as a null placeholder** appears in `close_for_period` (3 rows) and
`close_workday` (2 rows), alongside ordinary blanks. Both become null.

**Types.** Every column arrives as text. `calendar_year`, `calendar_month`,
`fiscal_year`, `fiscal_quarter`, `fiscal_period`, `day_of_week_number`,
`business_day_of_period`, `business_day_index` and `close_workday` become integers;
the three date columns become dates; the seven `is_` columns become booleans; the rest
stay text.

## 1.7 Silver quality standards

Each is checked after the Silver build; a failure stops the pipeline rather than
propagating to Gold.

1. Every organization row has a 9-character EIN matching `^[0-9]{9}$`.
2. `ein` is unique in `organization`.
3. `(ein, tax_prd, formtype)` is unique in `filing`. The two-column form fails on one
   organization that filed two form types for the same period, see 1.6.
4. Every `filing.ein` exists in `organization`: no orphan filings.
5. Every `tax_prd` is a valid date in the range 2000-01-01 to today.
6. Financial fields are integer or null, never string, never empty string.
7. Every `ntee_code` is either a code present in the category lookup or `UNKNOWN`.
8. Organization row count equals the manifest's EIN count for that pull.
9. The sum of `records` across the pull's ledger rows equals `total_results`, and
   the count of unique EINs is within a handful of it (see 1.10).
10. Every row carries a non-null `pulled_at`.
11. `calendar_date` is unique, and every date from 2000-07-01 to 2028-06-30 is present
    except the three known gaps.
12. Every `filing.tax_prd` matches a `calendar_date`: no filing is orphaned by the
    calendar join.

Standards 11 and 12 do not conflict, and the three absent calendar dates are therefore
left as gaps rather than generated. `tax_prd` is a `YYYYMM` value converted to the last
calendar day of its month, and all three gaps fall mid-month (2019-08-15, 2021-03-13,
2025-06-02), so no filing can land on one. The gaps are recorded as a known limitation
of the supplied file; filling them would invent business-day and holiday values that no
source supports, and nothing in this project joins on a mid-month date.

### How the standards were applied in the build

- **Standard 5 is enforced on filings with financial data only.** The Silver build found
  47 filings dated 1990 to 1999. None has financial data, and they would also fall before
  the calendar's first date. They stay in Silver, because the instructor's rule is to keep
  anything with value unless there is a stated reason to drop it, and the build logs how
  many there are (47).
- **Standard 9 is not coded in `02a`.** The notebook gates on the manifest's
  `org_files_match` and `full_run` checks instead (2.5), because `complete` is
  permanently false for the reason in 1.10.
- **Standard 12 is checked at Gold,** where the calendar is joined: all 35,066 filings
  with data match a calendar date.

## 1.8 Combining the two sources

The nonprofit data alone cannot answer question 9, and would answer question 7
incorrectly. Bastion Analytics runs a **July–June fiscal year**, so a filing whose
period ends in June 2024 belongs to a different fiscal year than a calendar-year
reading would suggest.

**Only 52% of sample filings end in December.** The rest end in June (25%), and in
September, October, April, May and November. Assigning a calendar year would misplace
nearly half the data.

No other external data is needed. The three code-to-meaning lookups (NTEE category,
subsection, foundation type) are not available from the API in any form and will be
typed once from IRS documentation into small static files.

Codes observed in the sample, which the lookups must at minimum cover: subsection 3,
4, 5, 7, 92; foundation 0, 3, 4, 15, 16; NTEE letters A, B, C, E, M, N, O, P, T, W, X.

## 1.9 Business calendar join

**Match field:** `filing.tax_prd`, converted from its raw `YYYYMM` integer to the last
calendar day of that month, joined to `calendar_date` in the cleaned calendar table.

Worked example: a filing with `tax_prd` `202406` becomes `2024-06-30`, which matches
one calendar row and yields `fiscal_year` 2024 and `fiscal_quarter` 4.

**Calendar fields used:** `calendar_date` (join key), `fiscal_year`, `fiscal_quarter`,
`fiscal_period`, `fiscal_period_name`. The remaining columns (business-day counting,
holidays, close deadlines) are ingested and cleaned but are not expected to be needed:
a tax period end is a date in the calendar whether or not the office was open.

The calendar covers fiscal years 2001 through 2028, which comfortably spans the
2011–2024 range of usable filings.

## 1.10 Known source limitation: unstable pagination

The 2026-12-10 pull returned 7,958 organization entries across 319 pages, but only
**7,957 distinct EINs**. One organization was returned twice and one was never
returned at all.

**Cause, traced to the exact rows.** EIN `030308979` appears as the last entry of
page 303 and the first entry of page 304:

| Page | Position | EIN | Name |
| --- | --- | --- | --- |
| 303 | 24 (last) | 03-0308979 | Protestant Episcopal Church In The United States Of America |
| 304 | 0 (first) | 03-0308979 | Protestant Episcopal Church In The United States Of America |

The search endpoint returns results sorted by organization name, and pages are
requested by offset: page 304 means "skip the first 7,600 rows". Names are not
unique, and pages 303 and 304 fall inside a long run of parishes sharing one name.
With no unique tiebreaker, the relative order of identically-named rows is not fixed
between calls, so the block settled differently in the three seconds between the two
requests. One row was served twice; one row below the boundary was skipped.

**This is a property of the API, not of the data or of the ingestion code.** All
7,958 organizations exist at the source. The pull requested all 319 pages and
received all 319, every one HTTP 200.

The two standard fixes are unavailable here: the endpoint accepts no sort parameter,
so a unique tiebreaker such as EIN cannot be requested, and it offers no cursor-based
paging, where each page would resume after a named record rather than at a numeric
offset.

**Decision: accepted and documented.** One organization in 7,958 is 0.013% of the
population and does not move any answer to any of the nine client questions, not the
largest-by-income ranking, not the reserve ratios, not the deficit streaks.

**What makes this acceptable is that it is measured rather than assumed.** The
completeness check in `read_eins` compares unique EINs against the API's own
`total_results` and reported the discrepancy immediately, before anything was built
on top of it. Without that one line the gap would have been invisible through Silver,
Gold and every chart.

**Options considered and not taken:** re-pulling the affected pages, re-running the
whole search into a second folder and taking the union of both EIN sets, and
cross-checking against the ten `ntee[id]` category searches, which have entirely
different page boundaries. Any of these would probably recover the missing
organization, and none of them would guarantee a third is not lost the same way. The
check stays in place for every future pull, and a materially larger gap would be
investigated rather than accepted.

---

## 1.11 What the Silver build found

Things the build turned up that the exploration did not, recorded so they are not
rediscovered.

- **Everything is read as text first.** Letting pandas guess types would turn `ein` and
  `tax_prd` into numbers and damage them. Silver reads the raw JSON with integers and
  decimals kept as text, then converts the columns that should be numbers on purpose. Whole-number money columns become nullable integers, so a missing value
  does not turn the column into floats.
- **EINs arrive as integers in the JSON,** so 2,958 of 7,957 lost their leading zero.
  They are padded back to nine characters, and never cast to a number (2.6).
- **`tax_pd` is a trap column.** It sits one letter from `tax_prd`, is empty in every
  row, and is dropped. `tax_prd` stays as text (`202406`), and a month-end date,
  `tax_prd_end`, is added beside it for the calendar join.
- **Silver and Gold are CSV files,** chosen over parquet because it needs no extra
  library and matches the brief's "structured files". A CSV forgets types, so the Gold
  build re-declares them when it reads Silver.
- **The calendar needed repairs, not just cleaning.** Besides the structural rows and the
  mixed date formats in 1.6, the cleaning also treats `NULL` and `-` as nulls, removes
  thousands separators from `business_day_index`, and accepts a sixth date format
  (`31-Dec-2012`). Validation then caught real errors in the supplied file: `day_of_week`
  wrong on 8 rows, `fiscal_year` wrong on 7 July 2017 rows, and single wrong or blank
  values in `calendar_year`, `calendar_month`, `fiscal_quarter` (2) and
  `fiscal_period_name`. Each is rebuilt from `calendar_date` using the July-to-June
  fiscal rule, after confirming the rule holds on every other row.

# 2. Proposed Solution

## 2.1 Architecture

```mermaid
flowchart TD
    API["ProPublica Nonprofit Explorer API<br/>search.json + organizations/{ein}.json"]
    CAL["business_calendar_from_hr.csv<br/>supplied file, 24 columns, uncleaned"]
    API -->|01_Ingest.ipynb| BRONZE
    CAL -->|01_Ingest.ipynb| BRONZE
    BRONZE["<b>Bronze</b>: local files<br/>raw JSON + the CSV byte-for-byte<br/>dated pull folders, append-only"]
    BRONZE -->|02a_bronzeToSilver.ipynb| SILVER
    BRONZE -->|02b_calendarToSilver.ipynb| SILVER
    SILVER["<b>Silver</b>: local CSV files<br/>cleaned, typed, near-3NF<br/>organization, filing, subtypes, lookups, calendar"]
    SILVER -->|03_silverToGold.ipynb| GOLD
    GOLD["<b>Gold</b>: local CSV files<br/>star schema: fact + dimensions"]
    GOLD -->|04_goldToSql.sql + .ipynb| SQL
    SQL["<b>SQL Server</b><br/>tables + lookup tables"]
    SQL --> VIEWS["4 views<br/>one per client question"]
    VIEWS --> ANALYSIS["SQL analysis script<br/>answers the questions"]
    VIEWS --> CHARTS["05_analytics.ipynb<br/>charts, reads views only"]
```

**Silver is built by two notebooks, not one.** `02a` handles the ProPublica data and
`02b` the HR calendar. They share no cleaning logic: different shapes, different
defects, different output tables. Neither depends on the other, so either can be
re-run alone when only one source changes. The letters rather than sequential numbers
are deliberate: they are peers at one stage, not steps in a chain.

Shared helpers live in `src/utils.py` (config, logging, ledger, HTTP session, atomic
file writes) and `src/ingest.py` (the pull steps). Notebooks orchestrate; modules
implement.

The calendar CSV is copied into Bronze unchanged, so the same rule holds for both
sources: Bronze is exactly what arrived, and all cleaning happens at Silver. Its
ingestion is recorded in the ledger like any API call.

`05_analytics.ipynb` reads from the SQL views only, never from the Gold files
directly, so the charts exercise the same path an analyst would use.

## 2.2 Silver layer design

Draft 1 of the Silver ERD was submitted 2026-12-03 as `Docs/01_silverDiagram.dbml`.

**Model chosen: near-3NF.** The medallion pattern puts normalisation at Silver and
denormalisation at Gold. Silver is meant to be a trustworthy version of the source that
could support any downstream use, not only this brief's questions, so it mirrors the
source's structure rather than any particular question's shape.

**Core entities:**

| Table | Grain | Key |
| --- | --- | --- |
| `organization` | one nonprofit | `ein` |
| `filing` | one return, one organization, one period, one form type | `(ein, tax_prd, formtype)` |
| `ntee_category`, `subsection`, `foundation_type`, `form_type` | one code | the code |
| `calendar` | one date | `calendar_date` |

`organization` → `filing` is one-to-many. Organizations with zero filings are retained.

**Key choice.** `(ein, tax_prd, formtype)` is the natural key, verified unique across
all 35,066 filings in the full pull. `(ein, tax_prd)` was the original choice and is
wrong: one organization filed two form types for the same period (1.6). Silver keeps the
real key so the data stays self-describing; Gold introduces surrogate keys.

**Known 3NF exception:** `zipcode` determines `city`, a transitive dependency. Left
unnormalised deliberately: a ZIP-to-city table adds a join and answers no question.

**Form-type variants: one wide `filing` table.** Beyond the 11-column shared core each
IRS form populates a different subset of the 207 columns, and the 990-PF shares nothing
outside that core with the other two. Two models were considered:

| | Five subtype tables | One wide table (chosen) |
| --- | --- | --- |
| Tables | `filing` plus `filing_990`, `filing_990ez`, `filing_990pf`, `filing_public_support` | `filing` alone |
| Columns retained | all 207 | all 207 |
| Nulls | few | many, by construction |
| Normalisation | 3NF-correct for a variant type | not normalised across variants |
| Build cost | five schemas, five loads, Gold joining five | one of each |
| Matches draft 1 ERD | no, would need rework | yes |

**Chosen: one wide table**, 57,458 rows (35,066 with financial data, 22,392 without),
keyed on `(ein, tax_prd, formtype)`.

Both options retain every column the API returns, so the instruction to keep anything
with value does not distinguish them. The decision was made on build time against a
fixed presentation date. The subtype split is recorded here as the better model and the
one to adopt if this were going to production rather than to a four-day deadline.

**What the choice costs.** The table is sparse: a 990-EZ row leaves all 115
990-PF-only columns null, and the reverse. Any query touching a form-specific column
must filter on `formtype` first, and no column outside the shared core can be assumed
populated. The 11 core columns and the three coalesced measures (1.6) are the only
fields safe to read without checking form type.

Denormalisation into a star schema still happens at Gold (2.3), as the medallion pattern
intends. A wide Silver table makes that easier rather than harder: the fact table is
built by selecting from one source instead of joining five.

The 11-column shared core was first found in the 31-organization sample and **held
exactly on the full pull**: `ein`, `formtype`, `tax_prd`, `tax_prd_yr`, `totrevenue`,
`totfuncexpns`, `totassetsend`, `totliabend`, `pct_compnsatncurrofcr`, `pdf_url` and
`updated` are present on all 35,066 filings with data, and nothing else is. Unlike the
volume projections, this part of the sample generalised. Structure is stable across a
source where magnitudes are not.

**Note:** draft 1 of the ERD, submitted 2026-12-03, already shows this single-table
form, so Silver needs no ERD rework.

## 2.3 Gold layer design

Gold is a small star schema built only for the four questions we chose to answer (1, 3, 6 and 9, see 3.3). It has one fact table and two dimension tables, saved as CSV files in `Gold/` and loaded into SQL Server.

![Gold star schema](02_goldDiagram.png)

The diagram source is `Docs/02_goldDiagram.dbml`.

```mermaid
erDiagram
    dim_organization ||--o{ fact_filing : "org_key"
    dim_date ||--o{ fact_filing : "date_key"

    fact_filing {
        int filing_key PK
        int org_key FK
        int date_key FK
        varchar form_name
        varchar tax_prd
        bigint revenue
        bigint expenses
        bigint surplus
        bigint assets
        bigint liabilities
        bigint net_assets
    }
    dim_organization {
        int org_key PK
        varchar ein
        varchar name
        varchar city
        varchar ntee_category
        varchar ntee_category_name
    }
    dim_date {
        int date_key PK
        date calendar_date
        int calendar_year
        int calendar_month
        int fiscal_year
        int fiscal_quarter
        int fiscal_period
        varchar fiscal_period_name
    }
```

| Table | One row is | Rows | Built from |
| --- | --- | --- | --- |
| `fact_filing` | one filing that has money figures | 35,066 | Silver `filing`, `form_type` |
| `dim_organization` | one nonprofit with at least one such filing | 3,755 | Silver `organization`, `ntee_category` |
| `dim_date` | one period-end date that a filing uses | 195 | Silver `calendar` |

### What each table holds

- `fact_filing` carries the four money figures every form type shares (`revenue`, `expenses`, `assets`, `liabilities`) and two worked-out columns: `surplus` (revenue minus expenses) and `net_assets` (assets minus liabilities). It also carries `form_name` and `tax_prd`, and points to the other two tables with `org_key` and `date_key`.
- `dim_organization` carries the name, city and NTEE category name, so an analyst reaches them in one join.
- `dim_date` carries the foundation's July-to-June fiscal year from the HR calendar. `date_key` is the date written as a number, such as `20240630`.

### Which question each table answers

| Question | Uses |
| --- | --- |
| Q1, largest by income and assets in the latest year | `fact_filing` (`revenue`, `assets`), `dim_organization` (name), `dim_date` (to find each latest year) |
| Q3, deficits two or more years in a row | `fact_filing` (`revenue`, `expenses`), `dim_organization`, `dim_date` |
| Q6, months of reserves | `fact_filing` (`net_assets`, `expenses`), `dim_organization` |
| Q9, fiscal year and June year-end | `fact_filing`, `dim_date` (`fiscal_year`, `fiscal_period_name`, `calendar_month`) |

### Why it is this small

- **Only filings with figures.** The 22,392 filings with no financial data cannot answer any of the four questions, so they stay in Silver.
- **Only organizations with such a filing.** That is 3,755 of the 7,957, because an organization with no figures never appears in any answer.
- **Only the dates filings land on.** That is 195 of the calendar's 10,224. Every filing matches a calendar date, so no filing is orphaned (standard 12).
- **No separate form type or category tables.** The form name sits inside `fact_filing` and the category name inside `dim_organization`. Four questions do not need more tables, and a smaller star is easier to explain and to query.
- **Replaces the earlier plan.** The first sketch had four dimensions (`dim_organization`, `dim_date`, `dim_form_type`, `dim_category`). Two of them folded into the others for the reasons above.

### Checks before writing

The Gold build stops if a key repeats, if a filing has no organization or no date, or if a money figure is missing.

`fact_filing` carries a clustered columnstore index in SQL Server (2.8). At about 35,000 rows no measurable speed difference is expected. It is there because it is the standard shape for a fact table and would matter at larger volumes, and that is stated here rather than claimed as a benefit.

---

## 2.4 Folder structure

```
Project_1/
├── config/
│   ├── config.toml             local settings (gitignored)
│   └── config.example.toml     template, committed
├── .env                        secrets (gitignored)
├── .env.example                template, committed
├── src/
│   ├── utils.py                config, logger, ledger, session, atomic writes
│   └── ingest.py               pull steps
├── 01_Ingest.ipynb
├── 02a_bronzeToSilver.ipynb     ProPublica data
├── 02b_calendarToSilver.ipynb   HR calendar
├── 03_silverToGold.ipynb
├── 04_goldToSql.sql            tables, columnstore index, views
├── 04_goldToSql.ipynb          loads Gold into SQL Server
├── 05_analytics.ipynb
├── Bronze/
│   ├── sample/                 exploration pull, 2026-12-01
│   ├── propublica/
│   │   └── 2026-12-10/         one folder per pull, never overwritten
│   │       ├── search/         page_000.json … page_318.json
│   │       ├── orgs/           org_030219309.json …
│   │       └── manifest.json   what this pull did, and whether it completed
│   └── hr/
│       └── 2026-12-10/
│           └── calendar/       business_calendar_from_hr.csv, copied unchanged
├── Silver/
├── Gold/
├── logs/
│   ├── ingest_2026-12-10.log   human-readable run narrative
│   └── ledger.jsonl            one row per operation, append-only
└── Docs/
    ├── Solution_Design_Document.md
    ├── 01_silverDiagram.dbml
    ├── 02_goldDiagram.dbml
    ├── 02_goldDiagram.png
    └── Silver_Data_Dictionary.pdf
```

Source, endpoint and ingestion date are all readable from the Bronze path, as required.

**Each source gets its own tree**, so `Bronze/<source>/<date>/<kind>/` holds for both.
The HR calendar is not a ProPublica artefact and does not belong inside a ProPublica pull
folder, though the two share a run date so that one notebook run produces one dated
snapshot across both sources.

**`Bronze/hr/` is tracked in git, unlike `Bronze/propublica/`.** The ProPublica data is
regenerable by anyone with the code and an internet connection, so committing 87 MB of it
would buy nothing. The HR calendar is a supplied file with no public source: if this
repository does not hold it, a fresh clone cannot run Silver at all. At 1.4 MB that costs
git nothing, and it is what makes the pipeline reproducible by someone other than its
author.

## 2.5 Repeated pulls

Each run of `01_Ingest.ipynb` writes to `Bronze/propublica/<pull date>/`. A run never
writes into an earlier pull's folder, so a previous pull cannot be overwritten or
partially modified. Each dated folder is a complete snapshot of the source as of that
date.

Three mechanisms make a pull safe to interrupt and resume:

**Atomic writes.** Every response is written to `<name>.json.tmp` and then renamed.
Renaming is atomic, so a file either does not exist or is complete, never truncated.

**The ledger.** Every API call appends one JSON line to `logs/ledger.jsonl` recording
timestamp, kind, run date, item, HTTP status, and record count (or error text). It is
append-only; a crash loses at most the final line.

**Resume.** Before looping, each pull step reads the ledger and builds the set of items
already completed *in this run*, and skips them. The `run` field scopes this: without
it, a completed earlier pull would make a new, empty folder appear finished.
`RESUME_DATE` in the notebook pins a run to an earlier date so an interrupted pull is
resumed into its original folder rather than started fresh.

**Completeness.** `manifest.json` records what the pull attempted and achieved. It
carries a `complete` flag and a `checks` object naming each of the four conditions
behind it:

| Check | Asks |
| --- | --- |
| `search_pages_match` | are all search pages on disk? |
| `org_files_match` | do organization files plus known-missing equal attempted? |
| `source_count_match` | does the number attempted equal the API's reported total? |
| `full_run` | was `max_orgs` 0, i.e. a real pull and not a capped test? |

**`complete` is `false` for the 2026-12-10 pull, and will be false for every future
pull**, because `source_count_match` fails permanently: 7,957 attempted against 7,958
reported, the one organization lost to unstable pagination (1.10). The flag was left
strict rather than loosened, so the gap stays visible in the manifest instead of being
papered over. The alternative, redefining the check against the EINs actually found,
would have made the flag pass while hiding a real property of the source.

**Silver must therefore not gate on `complete`.** Doing so would reject every pull ever
made. Silver gates on `checks.org_files_match` and `checks.full_run`, the two that detect
a genuinely broken or truncated pull, and ignores `source_count_match`.

Keeping that tolerance in the loader rather than in `write_manifest` is deliberate:
ingest records facts, Silver applies policy. If the pagination gap ever widens from 1 to
400, Silver refuses on its own and no ingest code changes. Each Silver build still draws
from exactly one snapshot, never a mixture of two dates.

A reader of a single boolean cannot tell a one-organization source quirk from a crash at
organization 3,000. The named checks exist so that distinction survives into the record.

The calendar CSV is copied into its own dated Bronze tree rather than referenced in
place, so a snapshot stays self-contained. The copy is atomic: written to a `.tmp` name
and renamed, so an interrupted run leaves no truncated CSV that Silver would read as
real.

Its ledger row records the file's byte count and a SHA-256 of its contents, which is what
makes the file's identity verifiable rather than assumed. The supplied file ends with a
footer reading `Last updated 6/12/2024 by Finance Ops - please do not edit`, so revision
by hand is plainly something that happens. A later pull with the same path and a different
hash is then a revision detected, rather than a silent change that surfaces weeks later as
unexplained Silver numbers.

## 2.6 Audit logging

The brief requires a transformation log recording, for every operation: timestamp,
input file or table, output file or table, a description of the action, and who
performed it. API calls must record what was requested and how many records returned.

**Current state.** `logs/ledger.jsonl` covers the API-call half: timestamp, what was
requested (kind and item), HTTP status, record count. The operator is recorded once per
pull in `manifest.json` rather than on every ledger line: `performed_by` from
`cfg["run"]`, falling back to the OS account, which is recorded separately as `ran_as` so
that an unset name is detectable rather than silently substituted. No transformation log
exists yet for the Silver, Gold or SQL-load stages.

Log lines carry the full date as well as the time. A 54-minute pull started late in the
evening can cross midnight, and with the time alone the ordering of its lines would be
ambiguous; the date also lines them up against the ledger's ISO timestamps.

**Planned.** Extend the ledger schema with `actor`, `input` and `output` paths, and
`action`. The same `ledger()` helper serves all four stages, producing one append-only
log across the whole pipeline. Bronze records every run, as the brief requires, including
re-runs.

**Ledger contract: `item` types.** `load_done` compares `item` values by Python
equality, and the two producers write different types into the same field: search rows
write integers (page numbers), organization rows write strings (EINs, leading zeros
preserved). This works because each consumer compares like with like, but nothing
enforces it. Changing either producer's type would break resume **silently**: no
error, no crash; the set simply never matches and the pull repeats work it has already
done.

EINs must never be cast to `int`: `int("030308979")` is `30308979` and the leading zero
is gone for good. Any future normalisation of this field casts to `str`, which is
lossless for both page numbers and EINs.

## 2.7 Idempotency

Bronze is append-only: each run adds a dated pull. Every stage after it replaces what it
wrote previously rather than appending, so running any notebook twice leaves the same
result. This will be verified by running each notebook twice and comparing row counts,
as the brief directs.

Database portability is maintained by using SQLAlchemy with a single connection URL held
in `.env`, and standard SQL, so retargeting from SQL Server to PostgreSQL is a
configuration change.

## 2.8 SQL Server layer

`04_goldToSql.sql` rebuilds the database objects from nothing. It drops the three tables
if they exist, creates them, adds the columnstore index, and creates the views. Running
it empties the tables, so `04_goldToSql.ipynb` is run straight after to fill them. The
notebook reads the three Gold CSV files and appends them with the dimensions first and
the fact table last, because the fact table points to both.

| Object | Detail |
| --- | --- |
| `dim_organization` | Primary key `org_key`, unique `ein` (`CHAR(9)`), name, city, NTEE category and category name |
| `dim_date` | Primary key `date_key` (for example `20240630`), unique `calendar_date`, calendar and fiscal fields |
| `fact_filing` | Primary key `filing_key` (nonclustered), foreign keys to both dimensions, unique `(org_key, tax_prd, form_name)`, money columns as `BIGINT` |
| `cci_fact_filing` | Clustered columnstore index on `fact_filing`. The primary key is made nonclustered so the columnstore can be the table's clustered index |

| View | Question | What it returns |
| --- | --- | --- |
| `vw_largest_by_latest_year` | Q1 | One row per organization: its newest filing's revenue and assets |
| `vw_consecutive_deficit_years` | Q3 | One row per pair of back-to-back fiscal years that both ran a deficit |
| `vw_months_of_reserves` | Q6 | Net assets divided by one month of spending, newest filing, for organizations with spending above zero |
| `vw_filing_fiscal_year` | Q9 | One row per filing with its fiscal year, fiscal period and period-end month |

"Newest filing per organization" is found with `MAX(date_key)` in a common table
expression. A `ROW_NUMBER()` version was tried first and ran noticeably slower on the
development machine, so the simpler form was kept.

The connection is one SQLAlchemy URL in `.env`. The analytics notebook reads only the
views, and passes any values to SQL as parameters rather than building them into the text.

**Known gaps, not yet built:**

- **Lookup tables.** The brief requires lookup tables for coded values. Form name and
  NTEE category name are currently folded into the fact and organization tables (2.3),
  and no separate lookup tables exist in SQL Server yet.
- **SQL analysis script.** The brief requires a saved script of queries that answer the
  questions in SQL. The views exist, but the script does not.
- **The load notebook is not idempotent on its own.** Run twice without the `.sql` file
  in between, it fails on duplicate keys instead of replacing the rows (2.7). The `.sql`
  file followed by the notebook is repeatable.

**Analysis range.** The views use every year in the data. Section 1.3 says analysis
bounds on 2011 to 2024 and treats 2025 as incomplete, and the Q3 chart shows very small
bars before 2012 and in 2026 for that reason. Whether to bound the views is undecided.

---

# 3. Use Case

## 3.1 The client

A charitable foundation that makes grants to Vermont nonprofits. Before writing a
cheque it wants to know whether an organization is financially sound: is it growing, is
it running at a loss, does it hold reserves?

## 3.2 The client's questions

| # | Question |
| --- | --- |
| 1 | Which are the largest nonprofits by income and by assets, using each one's latest year? |
| 2 | Which organizations grew or shrank the most over five years? |
| 3 | Which organizations spent more than they took in for two or more years in a row? |
| 4 | Where does the money come from (donations, fees for services, investments) in each category? |
| 5 | Where is senior staff pay an unusually large share of spending? |
| 6 | How many months of spending does each organization hold in reserve? |
| 7 | What are the total income and total assets of the state's nonprofits each year, and how many organizations reported? |
| 8 | Which organizations owe the most compared with what they own? |
| 9 | Which of the foundation's fiscal years does each filing belong to, and how many organizations share the foundation's June year-end? |

## 3.3 Questions to be answered

The brief requires at least four. **Proposed set: 1, 3, 6 and 9**, pending confirmation.

| # | Why chosen | View |
| --- | --- | --- |
| 1 | Uses only the four fields shared by all three form types, so every organization is in scope. Exercises "latest filing per organization" and the exclusion of organizations with no filings. | `vw_largest_by_latest_year` |
| 3 | A per-organization time series with gap years handled, a different shape of problem from the rest, and the one most likely to be got subtly wrong. | `vw_consecutive_deficit_years` |
| 6 | The headline financial-health measure, and the one the client's grant decision actually turns on. Needs the correct net-assets field per form type and a guard against near-zero expenses. | `vw_months_of_reserves` |
| 9 | The only question requiring the business calendar, and therefore the one that justifies ingesting and cleaning it. Also the clearest demonstration that a calendar year would give the wrong answer. | `vw_filing_fiscal_year` |

Together these cover four different shapes of analysis (ranking, time series, ratio,
and a cross-source join) rather than four variations of the same query.

**Not chosen, with reasons:** Q4 and Q5 work only on full 990 filings, which excludes
44% of the sample's filings. Q5 additionally depends on `pct_compnsatncurrofcr`, which
the sample shows is constant per form type and carries no real value, so it would have
to be recomputed from raw compensation fields. Q2, Q7 and Q8 are all viable and Q7 is
the strongest candidate for a fifth if time allows: it reuses the calendar work from
Q9.

**Scope supports real comparison** on every axis the brief asks for: across time (14
years), across places (Vermont's towns), and across organizations (7,958, spanning
three IRS form types and eleven NTEE categories).

---

## Change log

| Date | Change |
| --- | --- |
| 2026-12-09 | First version. |
| 2026-12-09 | Business calendar changed from an API to a supplied CSV. Added its cleaning plan (1.6), revised 1.1, 1.8, 1.9, 2.1, 2.4, 2.5. Added the nine client questions and a proposed set of four (section 3). |
| 2026-12-10 | Search half of the Bronze pull run: 319 of 319 pages. Added 1.10 recording the unstable-pagination limitation and the one organization lost to it. Added the finding that organization names are not unique (1.6). Updated build status and 1.3 with real figures. |
| 2026-12-10 | Organization half of the Bronze pull run: 7,957 of 7,957, all HTTP 200, 51m30s, 87 MB. Bronze complete. Replaced every sample-based projection in 1.3 and 1.5 with actuals from 35,066 filings, and recorded that 52.8% of Vermont nonprofits have no financial filing at all: the answerable population is 3,755, not 7,958. Corrected the `filing` primary key to `(ein, tax_prd, formtype)` after the full pull disproved `(ein, tax_prd)` (1.6, 2.2). Replaced projected Silver row counts with actuals (2.2). Documented the `manifest.json` `checks` object, why `complete` is permanently false, and that Silver must not gate on it (2.5). Added the ledger `item` type contract and the `int`-cast hazard (2.6). Revised the `totliabend` placeholder figure from 21 of 40 to 1,861 of 3,288 and the usable year range to 2011–2024 within an observed 2003–2025. |
| 2026-12-11 | Deleted the dead `on_rerun` key from `config.toml`. Chose one wide `filing` table over the five-table subtype split and recorded the trade-off, what it costs in query discipline, and that Gold still denormalises to a star schema (2.2). |
| 2026-12-11 | Calendar ingestion built and run. `ingest_calendar` copies the file byte-for-byte into `Bronze/hr/<date>/calendar/` with an atomic write and ledgers its size and SHA-256. Recorded that the file carries a UTF-8 byte-order mark and must be read with `utf-8-sig` in Silver (1.6). Gave each source its own Bronze tree, corrected the folder diagram, and documented why `Bronze/hr/` is tracked while `Bronze/propublica/` is not (2.4). `config/config.toml` is now gitignored, with `config.example.toml` as the committed template. |
| 2026-12-11 | Split the Silver build in two: `02a_bronzeToSilver.ipynb` for the ProPublica data and `02b_calendarToSilver.ipynb` for the HR calendar, as peers at one stage rather than steps in a chain. Scaffolded `02b` with the ten cleaning steps from 1.6, and flagged the open decision on the three absent calendar dates. Updated the architecture diagram, folder tree and build status. |
| 2026-12-11 | Scaffolded `02a_bronzeToSilver.ipynb` with its twelve steps and a setup cell that gates on `checks.org_files_match` and `checks.full_run` rather than `complete`, as 2.5 requires. Corrected 1.4, which still described form-specific columns going into subtype tables after 2.2 chose a single wide table, and refreshed its column counts from the full pull (990 populates 67, not 68). Corrected quality standard 3 to the three-column key. Settled the three absent calendar dates: left as gaps, since all three fall mid-month and `tax_prd` is always a month-end, so standards 11 and 12 do not conflict (1.7). |
| 2026-12-14 | Designed the Gold layer (2.3): one fact table, `fact_filing`, and two dimensions, `dim_organization` and `dim_date`, holding only what questions 1, 3, 6 and 9 need. Added the star diagram (`Docs/02_goldDiagram.png`, source `Docs/02_goldDiagram.dbml`). The earlier four-dimension sketch folded the form type and category tables into the fact and organization tables. Updated build status. |
| 2026-12-14 | Built and ran the SQL layer and analytics: `04_goldToSql.sql` (three tables, clustered columnstore index on the fact table, four views), `04_goldToSql.ipynb` (loads the Gold CSVs) and `05_analytics.ipynb` (five charts reading the views). Added 2.8, a section under 1.7 on how the standards were applied, and 1.11 (what the Silver build found). Updated the architecture diagram and folder structure. Recorded the known gaps: lookup tables, the SQL analysis script, and the non-idempotent load notebook. |
