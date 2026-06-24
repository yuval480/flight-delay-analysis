"""
app.py — Flight Delay Analysis Application
Provides a CLI menu to run analytical queries against the SQLite database.
Emphasis: data management and SQL, not UI.
"""

import sqlite3, os, sys, textwrap

# Ensure UTF-8 output so box-drawing characters render on Windows consoles.
try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

DB_PATH = "flight_delays.db"


def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def print_table(rows, title=""):
    if not rows:
        print("  (no results)")
        return
    if title:
        print(f"\n{'─'*60}")
        print(f"  {title}")
        print(f"{'─'*60}")
    cols = rows[0].keys()
    widths = {c: max(len(c), max(len(str(r[c] or "")) for r in rows)) for c in cols}
    header = "  " + "  ".join(c.ljust(widths[c]) for c in cols)
    print(header)
    print("  " + "  ".join("─" * widths[c] for c in cols))
    for r in rows:
        print("  " + "  ".join(str(r[c] or "").ljust(widths[c]) for c in cols))
    print(f"\n  {len(rows)} row(s)\n")


# ── Individual query functions ────────────────────────────────────────────────

def q_airline_performance(conn):
    rows = conn.execute("""
        SELECT a.name AS airline,
               COUNT(*) AS total_flights,
               ROUND(AVG(f.arr_delay),2) AS avg_arr_delay_min,
               SUM(CASE WHEN f.arr_delay>15 THEN 1 ELSE 0 END) AS sig_delayed,
               ROUND(100.0*SUM(CASE WHEN f.arr_delay>15 THEN 1 ELSE 0 END)/COUNT(*),1) AS delay_rate_pct
        FROM flights f JOIN airlines a ON f.airline_code=a.airline_code
        WHERE f.cancelled=0
        GROUP BY f.airline_code ORDER BY avg_arr_delay_min DESC
    """).fetchall()
    print_table(rows, "Airline Performance — Average Arrival Delay")


def q_top_delayed_routes(conn):
    rows = conn.execute("""
        SELECT o.city||' ('||f.origin||')' AS origin,
               d.city||' ('||f.destination||')' AS destination,
               COUNT(*) AS flights,
               ROUND(AVG(f.arr_delay),1) AS avg_arr_delay,
               MAX(f.arr_delay) AS worst_delay
        FROM flights f
        JOIN airports o ON f.origin=o.iata_code
        JOIN airports d ON f.destination=d.iata_code
        WHERE f.cancelled=0
        GROUP BY f.origin,f.destination HAVING flights>=5
        ORDER BY avg_arr_delay DESC LIMIT 10
    """).fetchall()
    print_table(rows, "Top 10 Most Delay-Prone Routes")


def q_monthly_trend(conn):
    rows = conn.execute("""
        SELECT SUBSTR(flight_date,1,7) AS month,
               COUNT(*) AS total,
               SUM(cancelled) AS cancellations,
               ROUND(AVG(CASE WHEN cancelled=0 THEN arr_delay END),2) AS avg_arr_delay
        FROM flights GROUP BY month ORDER BY month
    """).fetchall()
    print_table(rows, "Monthly Delay Trend (2024)")


def q_delay_causes(conn):
    rows = conn.execute("""
        SELECT a.name AS airline,
               ROUND(SUM(COALESCE(db.carrier_delay,0)),0) AS carrier_mins,
               ROUND(SUM(COALESCE(db.weather_delay,0)),0) AS weather_mins,
               ROUND(SUM(COALESCE(db.nas_delay,0)),0) AS nas_mins,
               ROUND(SUM(COALESCE(db.late_aircraft_delay,0)),0) AS late_acft_mins
        FROM delay_breakdown db
        JOIN flights f ON db.flight_id=f.flight_id
        JOIN airlines a ON f.airline_code=a.airline_code
        GROUP BY f.airline_code ORDER BY carrier_mins DESC
    """).fetchall()
    print_table(rows, "Delay Cause Breakdown by Airline (minutes)")


def q_cancellation_rates(conn):
    rows = conn.execute("""
        WITH s AS (
            SELECT origin, COUNT(*) AS tot, SUM(cancelled) AS canc
            FROM flights GROUP BY origin HAVING tot>=20
        )
        SELECT ap.city||' ('||s.origin||')' AS airport,
               s.tot AS total_departures,
               s.canc AS cancellations,
               ROUND(100.0*s.canc/s.tot,2) AS cancel_rate_pct
        FROM s JOIN airports ap ON s.origin=ap.iata_code
        ORDER BY cancel_rate_pct DESC
    """).fetchall()
    print_table(rows, "Airport Cancellation Rates")


def q_data_quality(conn):
    total  = conn.execute("SELECT COUNT(*) FROM flights").fetchone()[0]
    canc   = conn.execute("SELECT COUNT(*) FROM flights WHERE cancelled=1").fetchone()[0]
    missing_breakdown = conn.execute("""
        SELECT COUNT(*) FROM flights f
        LEFT JOIN delay_breakdown db ON f.flight_id=db.flight_id
        WHERE f.cancelled=0 AND f.arr_delay>15 AND db.flight_id IS NULL
    """).fetchone()[0]
    null_weather = conn.execute("""
        SELECT COUNT(*) FROM delay_breakdown WHERE weather_delay IS NULL
    """).fetchone()[0]
    null_carrier = conn.execute("""
        SELECT COUNT(*) FROM delay_breakdown WHERE carrier_delay IS NULL
    """).fetchone()[0]

    print(f"\n{'─'*60}")
    print("  Data Quality Report")
    print(f"{'─'*60}")
    print(f"  Total flight records       : {total}")
    print(f"  Cancelled flights          : {canc} ({100*canc/total:.1f}%)")
    print(f"  Delayed >15 min, no cause  : {missing_breakdown}")
    print(f"  NULL weather_delay values  : {null_weather}")
    print(f"  NULL carrier_delay values  : {null_carrier}")
    print()


def q_window_rank(conn):
    rows = conn.execute("""
        SELECT ap.state,
               al.name AS airline,
               COUNT(*) AS flights,
               ROUND(AVG(f.arr_delay),1) AS avg_delay,
               RANK() OVER (PARTITION BY ap.state ORDER BY AVG(f.arr_delay) DESC) AS rank_in_state
        FROM flights f
        JOIN airports ap ON f.origin=ap.iata_code
        JOIN airlines al ON f.airline_code=al.airline_code
        WHERE f.cancelled=0
        GROUP BY ap.state,f.airline_code HAVING flights>=5
        ORDER BY ap.state,rank_in_state LIMIT 30
    """).fetchall()
    print_table(rows, "Airline Delay Rank by Departure State (window fn)")


def q_custom(conn):
    print("\n  Enter SQL query (end with ';' on a new line):")
    lines = []
    while True:
        line = input("  sql> ")
        lines.append(line)
        if line.strip().endswith(";"):
            break
    sql = "\n".join(lines).rstrip(";")
    try:
        rows = conn.execute(sql).fetchall()
        print_table(rows, "Custom Query Results")
    except Exception as e:
        print(f"\n  ERROR: {e}\n")


# ── Menu ─────────────────────────────────────────────────────────────────────

MENU = [
    ("Airline performance overview",         q_airline_performance),
    ("Top 10 most delay-prone routes",        q_top_delayed_routes),
    ("Monthly delay trend",                   q_monthly_trend),
    ("Delay cause breakdown (carrier/weather/NAS)", q_delay_causes),
    ("Airport cancellation rates",            q_cancellation_rates),
    ("Data quality report",                   q_data_quality),
    ("Airline rank by state (window fn)",     q_window_rank),
    ("Run custom SQL query",                  q_custom),
]


def main():
    if not os.path.exists(DB_PATH):
        print(f"Database not found at {DB_PATH}. Run etl.py first.")
        return

    conn = connect()
    print("\n╔══════════════════════════════════════════╗")
    print("║   Flight Delay Analysis System           ║")
    print("║   Data Management Project 2026           ║")
    print("╚══════════════════════════════════════════╝")

    while True:
        print("\nAvailable analyses:")
        for i, (label, _) in enumerate(MENU, 1):
            print(f"  {i}. {label}")
        print("  0. Exit")

        choice = input("\nSelect option: ").strip()
        if choice == "0":
            break
        try:
            idx = int(choice) - 1
            if 0 <= idx < len(MENU):
                MENU[idx][1](conn)
            else:
                print("  Invalid choice.")
        except ValueError:
            print("  Please enter a number.")

    conn.close()
    print("Goodbye.")


if __name__ == "__main__":
    main()
