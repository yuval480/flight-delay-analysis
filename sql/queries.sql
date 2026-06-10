-- ============================================================
-- Flight Delay Management System — Representative SQL Queries
-- ============================================================

-- Q1. Average arrival delay per airline (excluding cancelled flights)
--     Demonstrates: aggregation, filtering NULLs, JOIN, ORDER BY
SELECT
    a.name                                  AS airline,
    COUNT(*)                                AS total_flights,
    ROUND(AVG(f.arr_delay), 2)              AS avg_arr_delay_min,
    SUM(CASE WHEN f.arr_delay > 15 THEN 1 ELSE 0 END) AS significantly_delayed,
    ROUND(100.0 * SUM(CASE WHEN f.arr_delay > 15 THEN 1 ELSE 0 END)
          / COUNT(*), 1)                    AS delay_rate_pct
FROM flights f
JOIN airlines a ON f.airline_code = a.airline_code
WHERE f.cancelled = 0
GROUP BY f.airline_code
ORDER BY avg_arr_delay_min DESC;


-- Q2. Top 10 most delay-prone routes (origin → destination pairs)
--     Demonstrates: composite GROUP BY, HAVING, multi-JOIN
SELECT
    o.city || ' (' || f.origin || ')' AS origin,
    d.city || ' (' || f.destination || ')' AS destination,
    COUNT(*)                          AS num_flights,
    ROUND(AVG(f.arr_delay), 1)        AS avg_arr_delay,
    MAX(f.arr_delay)                  AS worst_delay
FROM flights f
JOIN airports o ON f.origin      = o.iata_code
JOIN airports d ON f.destination = d.iata_code
WHERE f.cancelled = 0
GROUP BY f.origin, f.destination
HAVING num_flights >= 5
ORDER BY avg_arr_delay DESC
LIMIT 10;


-- Q3. Monthly delay trend (2024 H1)
--     Demonstrates: string functions on dates, time-series aggregation
SELECT
    SUBSTR(f.flight_date, 1, 7)         AS year_month,
    COUNT(*)                            AS total_flights,
    SUM(f.cancelled)                    AS cancellations,
    ROUND(AVG(CASE WHEN f.cancelled=0 THEN f.arr_delay END), 2) AS avg_arr_delay
FROM flights f
GROUP BY year_month
ORDER BY year_month;


-- Q4. Delay cause breakdown (what percentage of delay minutes is weather vs carrier?)
--     Demonstrates: normalised table JOIN, NULL-safe SUM, ratio computation
SELECT
    a.name                                              AS airline,
    ROUND(SUM(COALESCE(db.carrier_delay,    0)), 0)    AS carrier_mins,
    ROUND(SUM(COALESCE(db.weather_delay,    0)), 0)    AS weather_mins,
    ROUND(SUM(COALESCE(db.nas_delay,        0)), 0)    AS nas_mins,
    ROUND(SUM(COALESCE(db.late_aircraft_delay,0)),0)   AS late_aircraft_mins,
    ROUND(SUM(
        COALESCE(db.carrier_delay,0) + COALESCE(db.weather_delay,0) +
        COALESCE(db.nas_delay,0)    + COALESCE(db.late_aircraft_delay,0)
    ), 0)                                              AS total_attributed_mins
FROM delay_breakdown db
JOIN flights  f ON db.flight_id  = f.flight_id
JOIN airlines a ON f.airline_code = a.airline_code
GROUP BY f.airline_code
ORDER BY total_attributed_mins DESC;


-- Q5. Airports with highest cancellation rates (min 20 departures)
--     Demonstrates: subquery / CTE, percentage calculation
WITH airport_stats AS (
    SELECT
        origin,
        COUNT(*)            AS total_dep,
        SUM(cancelled)      AS cancelled_dep
    FROM flights
    GROUP BY origin
    HAVING total_dep >= 20
)
SELECT
    ap.city || ' (' || s.origin || ')' AS airport,
    s.total_dep,
    s.cancelled_dep,
    ROUND(100.0 * s.cancelled_dep / s.total_dep, 2) AS cancel_rate_pct
FROM airport_stats s
JOIN airports ap ON s.origin = ap.iata_code
ORDER BY cancel_rate_pct DESC;


-- Q6. Flights with missing delay attribution (data quality check)
--     Demonstrates: LEFT JOIN for NULLs, data quality monitoring query
SELECT
    COUNT(*) AS flights_missing_breakdown
FROM flights f
LEFT JOIN delay_breakdown db ON f.flight_id = db.flight_id
WHERE f.cancelled = 0
  AND f.arr_delay > 15
  AND db.flight_id IS NULL;


-- Q7. Window function: rank airlines by delay rate within each state
--     Demonstrates: window functions (RANK OVER PARTITION)
SELECT
    ap.state,
    al.name                                         AS airline,
    COUNT(*)                                        AS flights,
    ROUND(AVG(f.arr_delay), 1)                      AS avg_delay,
    RANK() OVER (
        PARTITION BY ap.state
        ORDER BY AVG(f.arr_delay) DESC
    )                                               AS rank_in_state
FROM flights f
JOIN airports  ap ON f.origin      = ap.iata_code
JOIN airlines  al ON f.airline_code = al.airline_code
WHERE f.cancelled = 0
GROUP BY ap.state, f.airline_code
HAVING flights >= 5
ORDER BY ap.state, rank_in_state;
