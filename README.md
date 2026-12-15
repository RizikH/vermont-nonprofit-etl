# Vermont Nonprofit Financial Health: Data Pipeline

An end-to-end data pipeline built for the EY Data Engineering cohort (Project 1,
Bastion Analytics). It pulls every Vermont nonprofit and its IRS filing history from
the ProPublica Nonprofit Explorer API, moves the data through a Bronze → Silver → Gold
medallion architecture, loads the Gold layer into SQL Server, and answers the client's
questions with SQL views and Python charts.

**Scope:** all 7,957 Vermont nonprofits the pull obtained (the API reported 7,958, see
SDD 1.10) and their 57,458 filings. 35,066 of those filings, from 3,755 nonprofits, carry
financial figures, mostly from 2011 to 2024. The rest have no financial data and stay in
Silver.

## Pipeline

| Stage | Notebook / script | What it does |
| --- | --- | --- |
| Ingest | `01_Ingest.ipynb` | Pages the search endpoint, then calls each EIN. Saves raw JSON to Bronze, and copies the HR calendar in unchanged. |
| Clean | `02a_bronzeToSilver.ipynb` | Flattens, types, deduplicates and normalises the API data into Silver tables (CSV). |
| Clean | `02b_calendarToSilver.ipynb` | Cleans the HR business calendar into the Silver calendar table (CSV). |
| Shape | `03_silverToGold.ipynb` | Builds the Gold star schema: one fact table and two dimensions (CSV). |
| Load | `04_goldToSql.sql` | Creates the SQL Server tables, a columnstore index on the fact table, and the four views. |
| Load | `04_goldToSql.ipynb` | Loads the three Gold files into those tables. |
| Analyse | `05_analytics.ipynb` | Reads the SQL views and draws one chart per question. |

`00_testCalls.ipynb` is the early exploration of the API. It is not part of the pipeline.

Shared code lives in `src/`: `utils.py` holds generic plumbing (config, logging,
audit ledger, retrying HTTP session, atomic file writes); `ingest.py` holds the pull
steps. Notebooks orchestrate, modules implement.

## Client questions answered

| Question | View | Chart |
| --- | --- | --- |
| Q1: largest nonprofits by income and assets, latest year | `vw_largest_by_latest_year` | Top 10 by revenue and by assets |
| Q3: more than they took in, two or more years in a row | `vw_consecutive_deficit_years` | Nonprofits in a second straight deficit year, by year |
| Q6: months of spending held in reserve | `vw_months_of_reserves` | Distribution of months of reserves |
| Q9: fiscal year of each filing, and the June year-end | `vw_filing_fiscal_year` | Filings by period-end month, June highlighted |

## Design notes

- **Bronze is append-only.** Each run writes to `Bronze/propublica/<date>/` and never
  touches an earlier pull. Every dated folder is a complete snapshot.
- **Every pull is resumable.** Each API call is recorded in `logs/ledger.jsonl`;
  on restart the loop reads it and skips what it already has.
- **Files are written atomically**, to a temp name and then renamed, so a response is
  never half-written.
- **A pull that doesn't finish says so.** `manifest.json` records what each run
  achieved, and the Silver step refuses to build from an incomplete pull. It also
  records who ran it: set `performed_by` under `[run]` in `config/config.toml` if you
  want a human-readable name there. Leave it out and the manifest falls back to your
  operating-system account, which it records separately as `ran_as` either way.
- **Silver and Gold are CSV files.** A CSV forgets column types, so each step that reads
  one re-declares them (for example `ein` and `tax_prd` as text, dates parsed).
- **Settings over hardcoding.** Pulling a different state, or everything instead of a
  sample, is an edit to `config/config.toml`, not to code.
- **No secrets in notebooks.** Connection details and API keys load from `.env`,
  which is gitignored. The analytics notebook passes values to SQL as parameters.

## Layout

```
config/config.toml           local settings (gitignored)
config/config.example.toml   committed template
src/                   shared helper modules
Bronze/                raw API responses, one dated folder per pull
Silver/                cleaned, near-3NF tables (CSV)
Gold/                  star schema (CSV), loaded into SQL Server
logs/                  run logs and append-only audit ledger
Docs/                  design document, ERDs, data dictionary
```

`Bronze/propublica/`, Silver and Gold are gitignored: they are regenerable from the
code and the API. Three things are tracked on purpose:

- `Bronze/sample/`: the exploration pull behind the statistics in the design document
- `Bronze/hr/`: the supplied business calendar. Unlike the API data it has no public
  source, so if this repository does not hold it, a fresh clone cannot run Silver. 1.4 MB.
- `config/config.example.toml`: the template for the gitignored `config/config.toml`,
  which holds machine-specific paths

## Documentation

- `Docs/Solution_Design_Document.md`: the full design: data summary, cleaning
  methodology, architecture, ERDs, the SQL Server layer, and how the client's
  questions are answered
- `Docs/01_silverDiagram.dbml`: Silver layer ERD
- `Docs/02_goldDiagram.dbml` and `Docs/02_goldDiagram.png`: Gold star schema ERD
- `Docs/Silver_Data_Dictionary.pdf`: every column, its type, meaning and source

## Running it

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
```

You also need SQL Server running on your machine, the Microsoft ODBC Driver 18 for SQL
Server, and an empty database named `BastionAnalytics`.

Copy `.env.example` to `.env` and fill in the database URL, then
`config/config.example.toml` to `config/config.toml` and edit the two values marked
`EDIT THIS`: the path to the business calendar on your machine, and optionally your name
for the manifest. Then run the notebooks in numeric order, each top to bottom. `02a` and
`02b` are independent of each other and can run in either order.

For the SQL step, run `04_goldToSql.sql` in SQL Server Management Studio first. It drops
and recreates the tables, so it always starts clean. Then run `04_goldToSql.ipynb` to
fill them, and `05_analytics.ipynb` for the charts.

## Status

Built and run: Bronze, Silver, Gold, the SQL tables and four views, and the analytics
notebook. Still to build: the SQL lookup tables for coded values, and the saved script of
SQL analysis queries. The SDD (2.8) lists these and one other known gap.

## Source

[ProPublica Nonprofit Explorer API](https://projects.propublica.org/nonprofits/api/):
public, no authentication. Data originates from IRS Form 990 filings and the Exempt
Organizations Business Master File.
