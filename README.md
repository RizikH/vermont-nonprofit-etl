# Vermont Nonprofit Financial Health — Data Pipeline

An end-to-end data pipeline built for the EY Data Engineering cohort (Project 1,
Bastion Analytics). It pulls every Vermont nonprofit and its IRS filing history from
the ProPublica Nonprofit Explorer API, moves the data through a Bronze → Silver → Gold
medallion architecture, loads the Gold layer into SQL Server, and answers the client's
questions with SQL views and Python charts.

**Scope:** all 7,958 Vermont nonprofits, roughly 57,500 filings with financial data
across 2011–2024.

## Pipeline

| Stage | Notebook / script | What it does |
| --- | --- | --- |
| Ingest | `01_Ingest.ipynb` | Pages the search endpoint, then calls each EIN. Saves raw JSON to Bronze. |
| Clean | `02a_bronzeToSilver.ipynb` | Flattens, types, deduplicates and normalises the API data into Silver tables. |
| Clean | `02b_calendarToSilver.ipynb` | Cleans the HR business calendar into the Silver calendar table. |
| Shape | `03_silverToGold.ipynb` | Denormalises Silver into a star schema. |
| Load | `04_goldToSql.sql` | Loads Gold into SQL Server. |
| Analyse | `05_analytics.ipynb` | Reads the SQL views and builds the charts. |

Shared code lives in `src/`: `utils.py` holds generic plumbing (config, logging,
audit ledger, retrying HTTP session, atomic file writes); `ingest.py` holds the pull
steps. Notebooks orchestrate, modules implement.

## Design notes

- **Bronze is append-only.** Each run writes to `Bronze/propublica/<date>/` and never
  touches an earlier pull. Every dated folder is a complete snapshot.
- **Every pull is resumable.** Each API call is recorded in `logs/ledger.jsonl`;
  on restart the loop reads it and skips what it already has.
- **Files are written atomically** — to a temp name, then renamed — so a response is
  never half-written.
- **A pull that doesn't finish says so.** `manifest.json` records what each run
  achieved, and the Silver step refuses to build from an incomplete pull. It also
  records who ran it: set `performed_by` under `[run]` in `config/config.toml` if you
  want a human-readable name there. Leave it out and the manifest falls back to your
  operating-system account, which it records separately as `ran_as` either way.
- **Settings over hardcoding.** Pulling a different state, or everything instead of a
  sample, is an edit to `config/config.toml`, not to code.
- **No secrets in notebooks.** Connection details and API keys load from `.env`,
  which is gitignored.

## Layout

```
config/config.toml           local settings (gitignored)
config/config.example.toml   committed template
src/                   shared helper modules
Bronze/                raw API responses, one dated folder per pull
Silver/                cleaned, near-3NF tables
Gold/                  star schema, loaded into SQL Server
logs/                  run log and append-only audit ledger
Docs/                  design document, ERD, data dictionary
```

`Bronze/propublica/`, Silver and Gold are gitignored — they are regenerable from the
code and the API. Three things are tracked on purpose:

- `Bronze/sample/` — the exploration pull behind the statistics in the design document
- `Bronze/hr/` — the supplied business calendar. Unlike the API data it has no public
  source, so if this repository does not hold it, a fresh clone cannot run Silver. 1.4 MB.
- `config/config.example.toml` — the template for the gitignored `config/config.toml`,
  which holds machine-specific paths

## Documentation

- `Docs/Solution_Design_Document.md` — the full design: data summary, cleaning
  methodology, architecture, ERDs, and how the client's questions are answered
- `Docs/01_silverDiagram.dbml` — Silver layer ERD
- `Docs/Silver_Data_Dictionary.pdf` — every column, its type, meaning and source

## Running it

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill in the database URL, then
`config/config.example.toml` to `config/config.toml` and edit the two values marked
`EDIT THIS`: the path to the business calendar on your machine, and optionally your name
for the manifest. Then run the notebooks in numeric order, each top to bottom. `02a` and
`02b` are independent of each other and can run in either order.

## Source

[ProPublica Nonprofit Explorer API](https://projects.propublica.org/nonprofits/api/) —
public, no authentication. Data originates from IRS Form 990 filings and the Exempt
Organizations Business Master File.
