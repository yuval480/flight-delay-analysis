"""
Data generator: simulates real-world BTS (Bureau of Transportation Statistics)
flight delay data, airline reference data, and airport reference data —
mimicking what you'd download from Kaggle or data.gov.

Intentionally injects:
  - Missing values (weather delay, carrier delay sometimes NULL)
  - Duplicate rows (simulating a double-ingestion scenario)
  - Inconsistent airport codes (e.g. "JFK" vs "JFK " vs "jfk")
  - Cancelled flights with no delay values
"""

import csv, random, os, datetime

random.seed(42)

AIRLINES = [
    ("AA", "American Airlines"),
    ("DL", "Delta Air Lines"),
    ("UA", "United Airlines"),
    ("WN", "Southwest Airlines"),
    ("B6", "JetBlue Airways"),
    ("AS", "Alaska Airlines"),
    ("NK", "Spirit Airlines"),
    ("F9", "Frontier Airlines"),
]

AIRPORTS = [
    ("ATL", "Hartsfield-Jackson Atlanta International", "Atlanta", "GA", 33.6407, -84.4277),
    ("LAX", "Los Angeles International", "Los Angeles", "CA", 33.9425, -118.4081),
    ("ORD", "O'Hare International", "Chicago", "IL", 41.9742, -87.9073),
    ("DFW", "Dallas/Fort Worth International", "Dallas", "TX", 32.8998, -97.0403),
    ("DEN", "Denver International", "Denver", "CO", 39.8561, -104.6737),
    ("JFK", "John F. Kennedy International", "New York", "NY", 40.6413, -73.7781),
    ("SFO", "San Francisco International", "San Francisco", "CA", 37.6213, -122.379),
    ("SEA", "Seattle-Tacoma International", "Seattle", "WA", 47.4502, -122.3088),
    ("LAS", "Harry Reid International", "Las Vegas", "NV", 36.0840, -115.1537),
    ("MIA", "Miami International", "Miami", "FL", 25.7959, -80.2870),
    ("BOS", "Boston Logan International", "Boston", "MA", 42.3656, -71.0096),
    ("PHX", "Phoenix Sky Harbor International", "Phoenix", "AZ", 33.4373, -112.0078),
]

AIRPORT_CODES = [a[0] for a in AIRPORTS]

def random_date(start, end):
    delta = end - start
    return start + datetime.timedelta(days=random.randint(0, delta.days))

def maybe_dirty_code(code):
    """Inject realistic dirtiness into ~3% of airport codes."""
    r = random.random()
    if r < 0.015:
        return code.lower()          # lowercase
    elif r < 0.03:
        return code + " "            # trailing space
    return code

def generate_flights(n=2000):
    rows = []
    start = datetime.date(2024, 1, 1)
    end   = datetime.date(2024, 6, 30)
    flight_id = 1

    for _ in range(n):
        airline = random.choice(AIRLINES)[0]
        orig = random.choice(AIRPORT_CODES)
        dest = random.choice([c for c in AIRPORT_CODES if c != orig])
        flight_date = random_date(start, end)
        flight_num  = random.randint(100, 9999)

        # Scheduled times
        sched_dep = random.randint(500, 2200)
        flight_mins = random.randint(60, 360)
        sched_arr = (sched_dep + flight_mins) % 2400

        # Delay logic
        cancelled = random.random() < 0.03
        diverted  = (not cancelled) and random.random() < 0.005

        if cancelled:
            dep_delay = arr_delay = None
            carrier_delay = weather_delay = nas_delay = security_delay = late_aircraft_delay = None
            cancel_code = random.choice(["A", "B", "C", "D"])
        else:
            cancel_code = None
            dep_delay = max(-30, int(random.gauss(5, 25)))
            arr_delay = dep_delay + int(random.gauss(0, 10))

            if arr_delay > 15:                          # attributed delays
                pool = abs(arr_delay)
                carrier_delay    = random.randint(0, pool) if random.random() > 0.2 else None
                weather_delay    = random.randint(0, pool) if random.random() > 0.4 else None
                nas_delay        = random.randint(0, pool) if random.random() > 0.5 else None
                security_delay   = random.randint(0, 5)   if random.random() > 0.9 else 0
                late_aircraft_delay = random.randint(0, pool) if random.random() > 0.4 else None
            else:
                carrier_delay = weather_delay = nas_delay = security_delay = late_aircraft_delay = 0

        rows.append({
            "flight_id":          flight_id,
            "flight_date":        flight_date.isoformat(),
            "airline_code":       airline,
            "flight_number":      f"{airline}{flight_num}",
            "origin":             maybe_dirty_code(orig),
            "destination":        maybe_dirty_code(dest),
            "scheduled_dep_time": sched_dep,
            "scheduled_arr_time": sched_arr,
            "dep_delay":          dep_delay,
            "arr_delay":          arr_delay,
            "cancelled":          1 if cancelled else 0,
            "cancellation_code":  cancel_code,
            "diverted":           1 if diverted else 0,
            "carrier_delay":      carrier_delay,
            "weather_delay":      weather_delay,
            "nas_delay":          nas_delay,
            "security_delay":     security_delay,
            "late_aircraft_delay":late_aircraft_delay,
        })
        flight_id += 1

    # --- inject ~40 duplicate rows (simulating double-ingestion) ---
    dupes = random.sample(rows, 40)
    for d in dupes:
        rows.append(dict(d))   # exact duplicate

    random.shuffle(rows)
    return rows

def write_csv(rows, path, fields):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

os.makedirs("data", exist_ok=True)

# --- flights CSV ---
flights = generate_flights(2000)
flight_fields = [
    "flight_id","flight_date","airline_code","flight_number",
    "origin","destination","scheduled_dep_time","scheduled_arr_time",
    "dep_delay","arr_delay","cancelled","cancellation_code","diverted",
    "carrier_delay","weather_delay","nas_delay","security_delay","late_aircraft_delay"
]
write_csv(flights, "data/synthetic_flights_raw.csv", flight_fields)
print(f"Wrote {len(flights)} flight rows (incl. {40} injected duplicates)")

# --- airlines CSV ---
airline_rows = [{"code": c, "name": n} for c, n in AIRLINES]
write_csv(airline_rows, "data/synthetic_airlines.csv", ["code", "name"])
print(f"Wrote {len(airline_rows)} airlines")

# --- airports CSV ---
airport_rows = [
    {"iata_code": r[0], "name": r[1], "city": r[2], "state": r[3],
     "latitude": r[4], "longitude": r[5]}
    for r in AIRPORTS
]
write_csv(airport_rows, "data/synthetic_airports.csv", ["iata_code","name","city","state","latitude","longitude"])
print(f"Wrote {len(airport_rows)} airports")

print("Synthetic data generation complete (data/synthetic_*.csv).")
print("NOTE: The project loads the real BTS sample by default; these files are")
print("      an optional offline fallback and are not used by etl.py.")
