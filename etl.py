"""
etl.py — Extract, Transform, Load pipeline

Data source: real BTS (Bureau of Transportation Statistics) Airline On-Time
Performance data for 2024, a 10,000-row public sample
(data/flights_2024_sample.csv).

Data Management Challenges addressed:
  1. MULTI-SOURCE INTEGRATION — the flat BTS file embeds both flight facts and
                                airline/airport reference attributes; reference
                                tables are derived from it before loading.
  2. FORMAT NORMALISATION — flight numbers arrive as floats ("3535.0") and
                            airport codes may vary in case/whitespace; both are
                            normalised before insert.
  3. DUPLICATES   — repeated rows are detected via a composite natural key
                    before INSERT (also guarded by a DB UNIQUE constraint).
  4. MISSING VALUES — dep/arr delays are NULL for cancelled/diverted flights;
                      handled with explicit NULL semantics, not imputation.
  5. REFERENTIAL INTEGRITY — rows referencing unknown airline/airport codes
                              are quarantined to a rejection log.
"""

import sqlite3, csv, os, logging

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
log = logging.getLogger("etl")

DB_PATH      = "flight_delays.db"
SCHEMA_PATH  = "sql/schema.sql"
FLIGHTS_CSV  = "data/flights_2024_sample.csv"   # real BTS 2024 sample

# Carrier code -> official BTS/IATA airline name (small lookup; unknown codes
# fall back to the code itself so the NOT NULL name constraint never breaks).
CARRIER_NAMES = {
    "9E": "Endeavor Air",
    "AA": "American Airlines",
    "AS": "Alaska Airlines",
    "B6": "JetBlue Airways",
    "DL": "Delta Air Lines",
    "F9": "Frontier Airlines",
    "G4": "Allegiant Air",
    "HA": "Hawaiian Airlines",
    "MQ": "Envoy Air",
    "NK": "Spirit Airlines",
    "OH": "PSA Airlines",
    "OO": "SkyWest Airlines",
    "UA": "United Airlines",
    "WN": "Southwest Airlines",
    "YX": "Republic Airways",
}

# ── helpers ──────────────────────────────────────────────────────────────────

def clean_airport_code(raw: str) -> str:
    """Normalise airport codes: strip whitespace, uppercase."""
    return raw.strip().upper() if raw else raw

def clean_flight_number(raw: str) -> str:
    """BTS stores flight numbers as floats ('3535.0'); normalise to integer text."""
    if raw is None or raw.strip() == "":
        return ""
    try:
        return str(int(float(raw)))
    except (ValueError, TypeError):
        return raw.strip()

def int_or_none(v):
    try:
        return int(v) if v not in ("", None) else None
    except (ValueError, TypeError):
        return None

def float_or_none(v):
    try:
        return float(v) if v not in ("", None) else None
    except (ValueError, TypeError):
        return None

# ── reference-table derivation (multi-source integration) ────────────────────

def build_reference_csvs():
    """
    Derive airlines.csv and airports.csv from the flat BTS sample.

    The real BTS file embeds reference attributes (city/state per airport,
    carrier code per flight) inside every flight row. We scan it once to build
    clean reference tables so that referential integrity can be enforced.
    """
    airlines = {}   # code -> name
    airports = {}   # iata -> (city, state)

    with open(FLIGHTS_CSV, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            code = row["op_unique_carrier"].strip()
            if code and code not in airlines:
                airlines[code] = CARRIER_NAMES.get(code, code)

            for iata_col, city_col, state_col in (
                ("origin", "origin_city_name", "origin_state_nm"),
                ("dest",   "dest_city_name",   "dest_state_nm"),
            ):
                iata = clean_airport_code(row[iata_col])
                if iata and iata not in airports:
                    airports[iata] = (
                        row[city_col].strip(),
                        row[state_col].strip(),
                    )

    with open("data/airlines.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["code", "name"])
        for code in sorted(airlines):
            w.writerow([code, airlines[code]])

    with open("data/airports.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["iata_code", "name", "city", "state", "latitude", "longitude"])
        for iata in sorted(airports):
            city, state = airports[iata]
            # name not present in BTS feed -> use city as a human-readable label;
            # latitude/longitude unknown -> left blank (NULL in the schema).
            w.writerow([iata, city or iata, city, state, "", ""])

    log.info(f"Derived {len(airlines)} airlines and {len(airports)} airports "
             f"from {FLIGHTS_CSV}.")
    return len(airlines), len(airports)


# ── database setup ────────────────────────────────────────────────────────────

def init_db(conn):
    with open(SCHEMA_PATH) as f:
        conn.executescript(f.read())
    conn.commit()
    log.info("Schema initialised.")

# ── loaders ───────────────────────────────────────────────────────────────────

def load_reference_tables(conn):
    """Load airlines and airports (small, clean reference data)."""
    # Airlines
    with open("data/airlines.csv") as f:
        rows = list(csv.DictReader(f))
    conn.executemany(
        "INSERT OR IGNORE INTO airlines VALUES (:code, :name)", rows
    )
    log.info(f"Loaded {len(rows)} airlines.")

    # Airports
    with open("data/airports.csv") as f:
        rows = list(csv.DictReader(f))
    for r in rows:                       # empty lat/lon -> NULL
        r["latitude"]  = float_or_none(r["latitude"])
        r["longitude"] = float_or_none(r["longitude"])
    conn.executemany(
        "INSERT OR IGNORE INTO airports VALUES "
        "(:iata_code,:name,:city,:state,:latitude,:longitude)", rows
    )
    log.info(f"Loaded {len(rows)} airports.")
    conn.commit()


def load_flights(conn):
    """
    Load flights_raw.csv with:
      - airport code normalisation
      - duplicate detection (natural key)
      - referential integrity quarantine
      - NULL handling for delay fields
    """
    valid_airlines = {r[0] for r in conn.execute("SELECT airline_code FROM airlines")}
    valid_airports = {r[0] for r in conn.execute("SELECT iata_code FROM airports")}

    inserted = 0
    dup_count = 0
    rejected  = 0
    rejection_log = []

    seen_natural_keys = set()   # in-memory dedup guard (before DB UNIQUE constraint)

    with open(FLIGHTS_CSV, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            # ── 1. Normalise / map BTS fields ──────────────────────────────
            origin       = clean_airport_code(row["origin"])
            dest         = clean_airport_code(row["dest"])
            airline_code = row["op_unique_carrier"].strip()
            flight_num   = clean_flight_number(row["op_carrier_fl_num"])

            # ── 2. Referential integrity check ────────────────────────────
            if airline_code not in valid_airlines:
                rejection_log.append(("unknown_airline", row))
                rejected += 1
                continue
            if origin not in valid_airports or dest not in valid_airports:
                rejection_log.append(("unknown_airport", row))
                rejected += 1
                continue

            # ── 3. Duplicate detection via natural key ────────────────────
            nk = (row["fl_date"], flight_num, origin, dest)
            if nk in seen_natural_keys:
                dup_count += 1
                continue
            seen_natural_keys.add(nk)

            # ── 4. Type coercion + NULL handling ──────────────────────────
            cancelled = int(float(row["cancelled"]))

            flight_row = {
                "flight_date":        row["fl_date"],
                "airline_code":       airline_code,
                "flight_number":      flight_num,
                "origin":             origin,
                "destination":        dest,
                "scheduled_dep_time": int_or_none(row["crs_dep_time"]),
                "scheduled_arr_time": int_or_none(row["crs_arr_time"]),
                "dep_delay":          float_or_none(row["dep_delay"])   if not cancelled else None,
                "arr_delay":          float_or_none(row["arr_delay"])   if not cancelled else None,
                "cancelled":          cancelled,
                "cancellation_code":  row["cancellation_code"].strip() or None,
                "diverted":           int(float(row["diverted"])),
            }

            try:
                cur = conn.execute(
                    """INSERT OR IGNORE INTO flights
                       (flight_date,airline_code,flight_number,origin,destination,
                        scheduled_dep_time,scheduled_arr_time,dep_delay,arr_delay,
                        cancelled,cancellation_code,diverted)
                       VALUES
                       (:flight_date,:airline_code,:flight_number,:origin,:destination,
                        :scheduled_dep_time,:scheduled_arr_time,:dep_delay,:arr_delay,
                        :cancelled,:cancellation_code,:diverted)""",
                    flight_row
                )
            except sqlite3.IntegrityError as e:
                log.warning(f"Integrity error on row {row}: {e}")
                rejected += 1
                continue

            fid = cur.lastrowid
            if fid:                               # row was actually inserted
                inserted += 1
                # ── 5. Delay breakdown (separate table) ───────────────────
                if not cancelled:
                    bd = {
                        "flight_id":          fid,
                        "carrier_delay":      float_or_none(row.get("carrier_delay")),
                        "weather_delay":      float_or_none(row.get("weather_delay")),
                        "nas_delay":          float_or_none(row.get("nas_delay")),
                        "security_delay":     float_or_none(row.get("security_delay")),
                        "late_aircraft_delay":float_or_none(row.get("late_aircraft_delay")),
                    }
                    conn.execute(
                        """INSERT OR IGNORE INTO delay_breakdown VALUES
                           (:flight_id,:carrier_delay,:weather_delay,
                            :nas_delay,:security_delay,:late_aircraft_delay)""",
                        bd
                    )

    conn.commit()

    log.info(f"Flights inserted : {inserted}")
    log.info(f"Duplicates skipped: {dup_count}")
    log.info(f"Rows rejected    : {rejected}")

    # Write rejection log
    if rejection_log:
        with open("reports/rejection_log.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["reason", "row_data"])
            for reason, r in rejection_log:
                w.writerow([reason, str(r)])
        log.info(f"Rejection log written to reports/rejection_log.csv")

    return {"inserted": inserted, "duplicates": dup_count, "rejected": rejected}


# ── main ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    os.makedirs("reports", exist_ok=True)
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)

    # Derive clean reference tables from the real BTS sample first.
    build_reference_csvs()

    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")

    init_db(conn)
    load_reference_tables(conn)
    stats = load_flights(conn)

    conn.close()
    print("\n=== ETL Summary ===")
    for k, v in stats.items():
        print(f"  {k:20s}: {v}")
    print(f"\nDatabase saved to: {DB_PATH}")
