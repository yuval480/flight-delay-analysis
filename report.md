# Flight Delay Analysis System
## Data Management Project — Report
**Due:** July 20, 2026

---

## 1. Application Overview

The **Flight Delay Analysis System** is a data-driven Python application that manages, integrates, and analyses **real US domestic flight delay data** using a relational SQLite database. The system ingests a public Bureau of Transportation Statistics (BTS) dataset, resolves real-world data quality issues, and exposes an interactive CLI for analysts to run SQL-powered queries on **10,000 flights covering all of 2024 (January–December)**.

The application is structured in three layers:

| Layer | File | Responsibility |
|---|---|---|
| Data Source | `data/flights_2024_sample.csv` | Real BTS On-Time Performance sample (10,000 flights) |
| ETL Pipeline | `etl.py` | Derives reference tables, normalises, validates, deduplicates, and loads data |
| Analytical App | `app.py` | Interactive CLI for SQL-based analysis |

> An optional synthetic generator (`generate_data.py`) is retained as an offline fallback only and is not part of the live pipeline.

---

## 2. Data Sources and Description

The application uses the **Bureau of Transportation Statistics (BTS) Airline On-Time Performance** dataset, a publicly available source distributed through the BTS TranStats portal and mirrored on Kaggle (`https://www.kaggle.com/datasets/`) and `data.gov`. The provided sample, `data/flights_2024_sample.csv`, is a real 10,000-row extract spanning the full 2024 calendar year.

The raw BTS feed is **flat**: each flight row embeds both flight facts and reference attributes (carrier code, airport city/state). The ETL therefore *derives* normalised reference tables from it before loading.

### Source files

| File | Rows | Description |
|---|---|---|
| `data/flights_2024_sample.csv` | 10,000 | Real BTS flight legs (delay, cancellation, diversion, attribution) |
| `data/airlines.csv` | 15 | Airline reference, derived: carrier code + name |
| `data/airports.csv` | 312 | Airport reference, derived: IATA code, city, state |

### Key fields (BTS → schema mapping)

- `fl_date` → `flight_date`, `op_unique_carrier` → `airline_code`, `op_carrier_fl_num` → `flight_number`, `origin`/`dest` → `origin`/`destination`, `crs_dep_time`/`crs_arr_time` → scheduled times, plus `dep_delay`, `arr_delay`, `cancelled`, `cancellation_code`, `diverted`.
- **Delay attribution fields** follow the BTS five-category system: carrier, weather, NAS (National Airspace System), security, and late arriving aircraft.

The loaded database contains **10,000 flights, 15 airlines, 312 airports, 122 cancelled and 42 diverted flights**.

---

## 3. Data Management Challenges

### 3.1 Multi-Source Integration

**Problem:** The BTS feed is denormalised — airline and airport reference data are embedded inside every flight row rather than supplied as separate tables.

**Solution:** `build_reference_csvs()` scans the sample once and derives clean `airlines.csv` (15 carriers) and `airports.csv` (312 airports, with city/state) before any flight is loaded. Carrier codes are mapped to readable names via a small lookup; unknown codes fall back to the code itself.

### 3.2 Format Normalisation

**Problem:** Real BTS data has inconsistent representations: flight numbers are stored as floats (`"3535.0"`), and airport codes can vary in case or whitespace when joined across upstream systems.

**Solution:** `clean_flight_number()` coerces `"3535.0"` → `3535`, and `clean_airport_code()` strips whitespace and uppercases every code before lookup or insert.

### 3.3 Missing Values

**Problem:** `dep_delay` and `arr_delay` are blank for flights that never completed normally — **122 cancelled** and **42 diverted** flights (164 rows with no arrival delay).

**Solution:** These are preserved as `NULL` with explicit semantics rather than imputed to zero, which would distort averages. `COALESCE(x, 0)` is applied only in aggregation queries where summing is meaningful. A dedicated data quality query (Q6 / menu option 6) checks for delayed flights missing a breakdown entry.

### 3.4 Referential Integrity & Duplicates

**Problem:** Raw data may reference airline or airport codes not present in the reference tables, or repeat rows after re-ingestion.

**Solution:** Before inserting any flight row, the ETL checks the code against in-memory sets loaded from the reference tables; invalid rows are quarantined to `reports/rejection_log.csv`. A composite natural key `(flight_date, flight_number, origin, destination)` guards against duplicates in memory, backed by a DB `UNIQUE` constraint. On this clean BTS sample, **0 rows were rejected and 0 duplicates were found** — the guards are defensive and demonstrably correct on valid input.

---

## 4. Database Design

### 4.1 Schema

```
airlines (airline_code PK, name)

airports (iata_code PK, name, city, state, latitude, longitude)

flights (flight_id PK,
         flight_date,
         airline_code FK → airlines,
         flight_number,
         origin FK → airports,
         destination FK → airports,
         scheduled_dep_time, scheduled_arr_time,
         dep_delay, arr_delay,
         cancelled, cancellation_code, diverted,
         UNIQUE (flight_date, flight_number, origin, destination))

delay_breakdown (flight_id PK/FK → flights,
                 carrier_delay, weather_delay,
                 nas_delay, security_delay, late_aircraft_delay)
```

### 4.2 Design Decisions

**`delay_breakdown` is a separate table (normalisation / vertical partitioning):**  
Delay-cause attribution is only meaningful for flights that actually operated. Cancelled flights (122) have no breakdown row at all, and storing the five attribution columns separately keeps the main `flights` table narrow and makes the "flights without attribution" query a simple LEFT JOIN rather than a multi-column `IS NULL` chain.

**`flight_id` as surrogate PK:**  
The natural key `(flight_date, flight_number, origin, destination)` is composite and bulky to reference from `delay_breakdown`. A surrogate integer PK keeps foreign keys concise.

**CHECK constraints on `cancelled`, `diverted`, `cancellation_code`:**  
Enforce domain values at the DB level, independent of application code.

**Five indexes** on `flight_date`, `airline_code`, `origin`, `destination`, `arr_delay` to support the dominant query patterns without over-indexing.

---

## 5. Representative SQL Queries

All queries are in `sql/queries.sql`.

### Q1 — Airline Performance (aggregation + JOIN)
```sql
SELECT a.name, COUNT(*) AS flights,
       ROUND(AVG(f.arr_delay), 2) AS avg_arr_delay_min,
       ROUND(100.0 * SUM(CASE WHEN f.arr_delay > 15 THEN 1 ELSE 0 END)
             / COUNT(*), 1) AS delay_rate_pct
FROM flights f JOIN airlines a ON f.airline_code = a.airline_code
WHERE f.cancelled = 0
GROUP BY f.airline_code ORDER BY avg_arr_delay_min DESC;
```
*Result: American Airlines highest avg delay (16.2 min, 27.1% rate); Republic Airways lowest (−3.16 min, 10.7%).*

### Q2 — Top Delay-Prone Routes (composite GROUP BY, HAVING)
Identifies origin–destination pairs with the worst average arrival delay, filtered to routes with ≥5 observed flights.

### Q3 — Monthly Trend (date string slicing)
```sql
SELECT SUBSTR(flight_date, 1, 7) AS month, AVG(arr_delay) AS avg_delay
FROM flights WHERE cancelled = 0
GROUP BY month ORDER BY month;
```
*July 2024 had the highest average delay (21.49 min) with 28 cancellations.*

### Q4 — Delay Cause Breakdown (COALESCE for NULL-safe aggregation)
Joins `delay_breakdown` to quantify how many delay-minutes per airline are attributable to carrier operations vs. weather vs. NAS.

### Q5 — Airport Cancellation Rates (CTE)
```sql
WITH s AS (SELECT origin, COUNT(*) AS tot, SUM(cancelled) AS canc
           FROM flights GROUP BY origin HAVING tot >= 20)
SELECT ap.city, ROUND(100.0 * s.canc / s.tot, 2) AS cancel_rate_pct
FROM s JOIN airports ap ON s.origin = ap.iata_code ORDER BY cancel_rate_pct DESC;
```
*Sarasota/Bradenton (SRQ) had the highest cancellation rate at 6.25% (min 20 departures).*

### Q6 — Data Quality Monitor (LEFT JOIN for missing breakdown)
Counts significantly delayed flights that lack delay attribution data — a data quality monitoring query. On this BTS sample it returns **0**, confirming every operated flight has a breakdown row; the query remains valuable for detecting gaps in future loads.

### Q7 — Window Function: Airline Rank by State
Uses `RANK() OVER (PARTITION BY state ORDER BY AVG(arr_delay) DESC)` to rank carriers within each departure state, demonstrating analytical SQL beyond simple aggregation.

---

## Summary

The project demonstrates:
- **Real-world data**: 10,000 flights from the public BTS 2024 On-Time Performance dataset
- **Multi-table relational design** with primary keys, foreign keys, UNIQUE constraints, and CHECK constraints
- **Four data management challenges** addressed in the ETL pipeline: multi-source integration, format normalisation, missing values, and referential integrity/duplicates
- **Seven SQL queries** ranging from basic aggregation to CTEs and window functions
- **Separation of concerns**: derived reference data, raw fact data, and normalised delay attribution in three logical layers
