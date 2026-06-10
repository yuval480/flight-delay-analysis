"""
etl.py — Extract, Transform, Load pipeline

Data Management Challenges addressed:
  1. DIRTY DATA   — inconsistent airport codes (case, trailing spaces)
  2. DUPLICATES   — exact duplicate rows from double-ingestion, detected
                    via a composite natural key before INSERT
  3. MISSING VALUES — delay breakdowns may be NULL for cancelled/on-time
                      flights; handled with explicit NULL semantics rather
                      than imputation, preserving fidelity
  4. REFERENTIAL INTEGRITY — rows referencing unknown airline/airport codes
                              are quarantined to a rejection log
"""

import sqlite3, csv, os, logging

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
log = logging.getLogger("etl")

DB_PATH     = "flight_delays.db"
SCHEMA_PATH = "sql/schema.sql"

# ── helpers ──────────────────────────────────────────────────────────────────

def clean_airport_code(raw: str) -> str:
    """Normalise airport codes: strip whitespace, uppercase."""
    return raw.strip().upper() if raw else raw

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

    with open("data/flights_raw.csv") as f:
        reader = csv.DictReader(f)
        for row in reader:
            # ── 1. Normalise dirty fields ──────────────────────────────────
            origin = clean_airport_code(row["origin"])
            dest   = clean_airport_code(row["destination"])

            # ── 2. Referential integrity check ────────────────────────────
            if row["airline_code"] not in valid_airlines:
                rejection_log.append(("unknown_airline", row))
                rejected += 1
                continue
            if origin not in valid_airports or dest not in valid_airports:
                rejection_log.append(("unknown_airport", row))
                rejected += 1
                continue

            # ── 3. Duplicate detection via natural key ────────────────────
            nk = (row["flight_date"], row["flight_number"], origin, dest)
            if nk in seen_natural_keys:
                dup_count += 1
                continue
            seen_natural_keys.add(nk)

            # ── 4. Type coercion + NULL handling ──────────────────────────
            cancelled = int(row["cancelled"])

            flight_row = {
                "flight_date":        row["flight_date"],
                "airline_code":       row["airline_code"],
                "flight_number":      row["flight_number"],
                "origin":             origin,
                "destination":        dest,
                "scheduled_dep_time": int_or_none(row["scheduled_dep_time"]),
                "scheduled_arr_time": int_or_none(row["scheduled_arr_time"]),
                "dep_delay":          float_or_none(row["dep_delay"])   if not cancelled else None,
                "arr_delay":          float_or_none(row["arr_delay"])   if not cancelled else None,
                "cancelled":          cancelled,
                "cancellation_code":  row["cancellation_code"] or None,
                "diverted":           int(row["diverted"]),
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
