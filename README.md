# Flight Delay Analysis System
> Data Management Project 2026

A relational database application for managing and analysing US domestic flight delay data.

## Quick Start

```bash
# 1. Generate synthetic data (mimics BTS / Kaggle dataset)
python data/generate_data.py

# 2. Run ETL: clean, deduplicate, validate, load into SQLite
python etl.py

# 3. Launch interactive CLI
python app.py
```

## Project Structure

```
flight_delays/
├── data/
│   ├── generate_data.py   # Synthetic BTS-schema data generator
│   ├── flights_raw.csv    # 2,040 rows (incl. 40 injected duplicates)
│   ├── airlines.csv       # 8 carriers
│   └── airports.csv       # 12 major US airports
├── sql/
│   ├── schema.sql         # DDL: tables, constraints, indexes
│   └── queries.sql        # 7 representative analytical queries
├── app.py                 # Interactive CLI application
├── etl.py                 # ETL pipeline (clean → validate → load)
├── flight_delays.db       # SQLite database (generated)
└── reports/
    ├── report.md          # 5-page project report
    └── rejection_log.csv  # Rows rejected during ETL (if any)
```

## Data Management Challenges

| Challenge | Approach |
|---|---|
| **Duplicate rows** | Natural key `(date, flight_num, origin, dest)` dedup in ETL + DB UNIQUE constraint |
| **Dirty airport codes** | `clean_airport_code()` strips/uppercases before lookup |
| **Missing delay values** | Preserved as NULL with explicit semantics; `COALESCE` in aggregations only |
| **Referential integrity** | Unknown codes quarantined to `rejection_log.csv` |

## Schema Overview

```
airlines ──< flights >── airports
                │
          delay_breakdown
```

- `flights`: core fact table, ~2,000 rows
- `delay_breakdown`: normalised delay attribution (avoids sparse NULLs in main table)
- Foreign keys enforced via `PRAGMA foreign_keys = ON`

## Sample Query Results

**Airline delay rates (Jan–Jun 2024):**
| Airline | Avg Delay | Delay Rate |
|---|---|---|
| JetBlue Airways | 9.67 min | 42.4% |
| American Airlines | 9.01 min | 36.8% |
| Southwest Airlines | 2.97 min | 29.6% |

## Requirements

- Python 3.8+
- Standard library only (sqlite3, csv, os) — no external dependencies needed to run
- `pandas` optional (only used internally by data generator)
