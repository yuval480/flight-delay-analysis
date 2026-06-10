# Flight Delay Analysis System
## Data Management Project — Report
**Due:** July 20, 2026

---

## 1. Application Overview

The **Flight Delay Analysis System** is a data-driven Python application that manages, integrates, and analyses US domestic flight delay data using a relational SQLite database. The system ingests multi-source data, resolves real-world data quality issues, and exposes an interactive CLI for analysts to run SQL-powered queries on ~2,000 flights covering January–June 2024.

The application is structured in three layers:

| Layer | File | Responsibility |
|---|---|---|
| Data Generation | `data/generate_data.py` | Simulates BTS/Kaggle flight + reference CSVs |
| ETL Pipeline | `etl.py` | Cleans, validates, deduplicates, and loads data |
| Analytical App | `app.py` | Interactive CLI for SQL-based analysis |

---

## 2. Data Sources and Description

The application models data from the **Bureau of Transportation Statistics (BTS) Airline On-Time Performance** dataset, which is publicly available on Kaggle (`https://www.kaggle.com/datasets/`) and `data.gov`. For this submission, a realistic synthetic dataset was generated that faithfully replicates the BTS schema and injects real-world data quality problems.

### Source files

| File | Rows | Description |
|---|---|---|
| `data/flights_raw.csv` | 2,040 | Flight legs with delay, cancellation, and diversion data |
| `data/airlines.csv` | 8 | Airline reference: IATA code + carrier name |
| `data/airports.csv` | 12 | Airport reference: IATA code, city, state, lat/lon |

### Key fields

- **flights_raw.csv**: `flight_date`, `airline_code`, `flight_number`, `origin`, `destination`, `dep_delay`, `arr_delay`, `cancelled`, `cancellation_code`, `carrier_delay`, `weather_delay`, `nas_delay`, `security_delay`, `late_aircraft_delay`
- **Delay attribution fields** follow the BTS five-category system: carrier, weather, NAS (National Airspace System), security, and late arriving aircraft.

---

## 3. Data Management Challenges

### 3.1 Duplicate Detection

**Problem:** Downstream systems sometimes ingest the same feed twice, resulting in exact duplicate rows. The raw dataset contained **40 injected duplicate records** (≈2%).

**Solution:** A composite natural key `(flight_date, flight_number, origin, destination)` was used to deduplicate during the ETL pipeline. An in-memory `seen_natural_keys` set prevents duplicate inserts before they even reach the database, and a `UNIQUE` constraint on the same four columns enforces integrity at the DB level as a second guard.

```
ETL result: 2,040 raw rows → 2,000 inserted, 40 duplicates discarded
```

### 3.2 Dirty / Inconsistent Data

**Problem:** Airport codes appeared in inconsistent forms: `"JFK"`, `"jfk"`, `"JFK "` (trailing space). This is common in real BTS data when codes are joined from different upstream systems.

**Solution:** A `clean_airport_code()` normalisation function strips whitespace and uppercases every code before lookup or insert. All three variants correctly resolve to `"JFK"`.

### 3.3 Missing Values

**Problem:** Delay attribution fields (`carrier_delay`, `weather_delay`, etc.) are `NULL` in the raw data for several legitimate reasons:
- The flight was **cancelled** — no departure occurred.
- The flight arrived **on time or early** — no delay to attribute.
- The airline **did not report** a cause even for a delayed flight.

**Solution:** NULLs are preserved with explicit semantics rather than imputed to zero, which would distort averages. `COALESCE(x, 0)` is applied only in aggregation queries where summing is meaningful. A dedicated data quality query (Q6 / menu option 6) counts flights with `arr_delay > 15` that are missing a breakdown entry, making the gap visible.

### 3.4 Referential Integrity

**Problem:** Raw data may reference airline or airport codes not present in reference tables.

**Solution:** Before inserting any flight row, the ETL checks the code against in-memory sets loaded from the reference tables. Invalid rows are quarantined to `reports/rejection_log.csv` rather than silently dropped or crashing.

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

**`delay_breakdown` is a separate table (1-NF / vertical partitioning):**  
Delay cause fields are NULL for ~35% of flights (cancelled or on-time). Storing them in a separate table avoids sparse NULLs in the main `flights` table and makes the "flights without attribution" query a simple LEFT JOIN rather than a multi-column IS NULL chain.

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
*Result: JetBlue highest avg delay (9.67 min, 42.4% rate); Southwest lowest (2.97 min, 29.6%).*

### Q2 — Top Delay-Prone Routes (composite GROUP BY, HAVING)
Identifies origin–destination pairs with the worst average arrival delay, filtered to routes with ≥5 observed flights.

### Q3 — Monthly Trend (date string slicing)
```sql
SELECT SUBSTR(flight_date, 1, 7) AS month, AVG(arr_delay) AS avg_delay
FROM flights WHERE cancelled = 0
GROUP BY month ORDER BY month;
```
*June 2024 had the highest average delay (8.70 min) with 14 cancellations.*

### Q4 — Delay Cause Breakdown (COALESCE for NULL-safe aggregation)
Joins `delay_breakdown` to quantify how many delay-minutes per airline are attributable to carrier operations vs. weather vs. NAS.

### Q5 — Airport Cancellation Rates (CTE)
```sql
WITH s AS (SELECT origin, COUNT(*) AS tot, SUM(cancelled) AS canc
           FROM flights GROUP BY origin HAVING tot >= 20)
SELECT ap.city, ROUND(100.0 * s.canc / s.tot, 2) AS cancel_rate_pct
FROM s JOIN airports ap ON s.origin = ap.iata_code ORDER BY cancel_rate_pct DESC;
```
*Phoenix (PHX) had the highest cancellation rate at 5.96%.*

### Q6 — Data Quality Monitor (LEFT JOIN for missing breakdown)
Counts significantly delayed flights that lack delay attribution data — essential for ongoing data quality monitoring.

### Q7 — Window Function: Airline Rank by State
Uses `RANK() OVER (PARTITION BY state ORDER BY AVG(arr_delay) DESC)` to rank carriers within each departure state, demonstrating analytical SQL beyond simple aggregation.

---

## Summary

The project demonstrates:
- **Multi-table relational design** with primary keys, foreign keys, UNIQUE constraints, and CHECK constraints
- **Four data management challenges** addressed in the ETL pipeline: duplicates, dirty codes, missing values, and referential integrity
- **Seven SQL queries** ranging from basic aggregation to CTEs and window functions
- **Separation of concerns**: reference data, raw fact data, and normalised delay attribution in three logical layers
