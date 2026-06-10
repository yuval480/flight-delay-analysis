-- ============================================================
-- Flight Delay Management System — Schema
-- ============================================================

-- Reference table: airlines
CREATE TABLE IF NOT EXISTS airlines (
    airline_code  TEXT PRIMARY KEY,
    name          TEXT NOT NULL
);

-- Reference table: airports
CREATE TABLE IF NOT EXISTS airports (
    iata_code   TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    city        TEXT NOT NULL,
    state       TEXT NOT NULL,
    latitude    REAL,
    longitude   REAL
);

-- Core fact table: one row per flight leg
CREATE TABLE IF NOT EXISTS flights (
    flight_id           INTEGER PRIMARY KEY,
    flight_date         TEXT    NOT NULL,          -- ISO-8601 date
    airline_code        TEXT    NOT NULL REFERENCES airlines(airline_code),
    flight_number       TEXT    NOT NULL,
    origin              TEXT    NOT NULL REFERENCES airports(iata_code),
    destination         TEXT    NOT NULL REFERENCES airports(iata_code),
    scheduled_dep_time  INTEGER,                   -- HHMM integer
    scheduled_arr_time  INTEGER,
    dep_delay           REAL,                      -- minutes; NULL if cancelled
    arr_delay           REAL,
    cancelled           INTEGER NOT NULL DEFAULT 0 CHECK (cancelled IN (0,1)),
    cancellation_code   TEXT    CHECK (cancellation_code IN ('A','B','C','D') OR cancellation_code IS NULL),
    diverted            INTEGER NOT NULL DEFAULT 0 CHECK (diverted IN (0,1)),
    UNIQUE (flight_date, flight_number, origin, destination)  -- dedup key
);

-- Normalised delay breakdown (only for delayed flights)
CREATE TABLE IF NOT EXISTS delay_breakdown (
    flight_id           INTEGER PRIMARY KEY REFERENCES flights(flight_id),
    carrier_delay       REAL,
    weather_delay       REAL,
    nas_delay           REAL,      -- National Airspace System
    security_delay      REAL,
    late_aircraft_delay REAL
);

-- Indexes for common query patterns
CREATE INDEX IF NOT EXISTS idx_flights_date        ON flights(flight_date);
CREATE INDEX IF NOT EXISTS idx_flights_airline     ON flights(airline_code);
CREATE INDEX IF NOT EXISTS idx_flights_origin      ON flights(origin);
CREATE INDEX IF NOT EXISTS idx_flights_destination ON flights(destination);
CREATE INDEX IF NOT EXISTS idx_flights_arr_delay   ON flights(arr_delay);
