# Flight Delay Analysis System
> Data Management Project 2026

A relational database application for managing and analysing **real US domestic flight delay data** from the Bureau of Transportation Statistics (BTS) Airline On-Time Performance dataset.

## Quick Start

```bash
# 1. Run ETL: derive reference tables, normalise, deduplicate, validate, load
#    Reads the real BTS sample at data/flights_2024_sample.csv
python etl.py

# 2. Launch interactive CLI
python app.py
```

> Tip (Windows): if the CLI banner raises a `UnicodeEncodeError`, run
> `set PYTHONIOENCODING=utf-8` first.

## Project Structure

```
flight_delays/
├── data/
│   ├── flights_2024_sample.csv  # REAL BTS 2024 sample — 10,000 flights
│   ├── airlines.csv             # 15 carriers   (derived from the sample)
│   └── airports.csv             # 312 airports  (derived from the sample)
├── sql/
│   ├── schema.sql         # DDL: tables, constraints, indexes
│   └── queries.sql        # 7 representative analytical queries
├── app.py                 # Interactive CLI application
├── etl.py                 # ETL pipeline (derive refs → normalise → validate → load)
├── generate_data.py       # OPTIONAL synthetic generator (offline fallback)
├── flight_delays.db       # SQLite database (generated)
└── reports/
    ├── report.md          # Project report
    └── rejection_log.csv  # Rows rejected during ETL (if any)
```

## Data Source

Real BTS Airline On-Time Performance data (publicly available via the BTS
TranStats portal and Kaggle). The provided sample `data/flights_2024_sample.csv`
contains **10,000 flights across all of 2024 (Jan–Dec)**, covering **15 carriers**
and **312 airports**. `generate_data.py` remains only as an optional offline
synthetic generator (writes `data/synthetic_*.csv`) and is **not** used by the ETL.

## Data Management Challenges

| Challenge | Approach |
|---|---|
| **Multi-source integration** | `airlines.csv` / `airports.csv` are *derived* from the flat BTS feed, which embeds reference attributes (carrier code, airport city/state) inside every flight row |
| **Format normalisation** | Flight numbers arrive as floats (`"3535.0"`) → coerced to integers; airport codes stripped/uppercased via `clean_airport_code()` |
| **Missing delay values** | `dep_delay`/`arr_delay` are NULL for cancelled/diverted flights; preserved as NULL with explicit semantics, `COALESCE` used only in aggregations |
| **Referential integrity** | Flights referencing unknown airline/airport codes are quarantined to `rejection_log.csv`; duplicates blocked by a natural-key guard + DB UNIQUE constraint |

## Schema Overview

```
airlines ──< flights >── airports
                │
          delay_breakdown
```

- `flights`: core fact table, ~10,000 rows
- `delay_breakdown`: normalised delay attribution (avoids sparse NULLs in main table)
- Foreign keys enforced via `PRAGMA foreign_keys = ON`

## Sample Query Results

**Airline performance (2024, excluding cancelled), highest vs lowest avg arrival delay:**
| Airline | Avg Delay | Delay Rate |
|---|---|---|
| American Airlines | 16.2 min | 27.1% |
| Frontier Airlines | 15.9 min | 29.2% |
| Delta Air Lines | 3.55 min | 16.6% |
| Republic Airways | −3.16 min | 10.7% |

## Requirements

- Python 3.8+
- Standard library only (sqlite3, csv, os) — no external dependencies needed to run
- `pandas` is **not** required (the optional synthetic generator uses only the standard library)
