-- 1. Anomaly rate by device
SELECT
    d.device_id,
    d.device_type,
    COUNT(r.reading_id) AS total_readings,
    SUM(CASE WHEN r.status IN ('WARN', 'ERR') THEN 1 ELSE 0 END) AS non_ok_readings,
    ROUND(
        100.0 * SUM(CASE WHEN r.status IN ('WARN', 'ERR') THEN 1 ELSE 0 END)
        / NULLIF(COUNT(r.reading_id), 0),
        2
    ) AS non_ok_percentage
FROM devices AS d
LEFT JOIN telemetry_readings AS r ON r.device_id = d.device_id
GROUP BY d.device_id, d.device_type
ORDER BY non_ok_percentage DESC, d.device_id;


-- 2. Consecutive readings with a temperature jump over 4 degrees
WITH ordered_readings AS (
    SELECT
        device_id,
        timestamp_utc,
        temp_c,
        LAG(timestamp_utc) OVER (
            PARTITION BY device_id ORDER BY timestamp_utc
        ) AS previous_timestamp_utc,
        LAG(temp_c) OVER (
            PARTITION BY device_id ORDER BY timestamp_utc
        ) AS previous_temp_c
    FROM telemetry_readings
)
SELECT
    device_id,
    previous_timestamp_utc,
    timestamp_utc,
    previous_temp_c,
    temp_c,
    ROUND(temp_c - previous_temp_c, 2) AS temperature_jump_c
FROM ordered_readings
WHERE previous_temp_c IS NOT NULL
  AND temp_c - previous_temp_c > 4.0
ORDER BY device_id, timestamp_utc;


-- 3. Temperature summaries in 15-minute UTC buckets by device type
SELECT
    d.device_type,
    strftime('%Y-%m-%dT%H:', r.timestamp_utc)
      || printf(
           '%02d',
           (CAST(strftime('%M', r.timestamp_utc) AS INTEGER) / 15) * 15
         )
      || ':00Z' AS bucket_start_utc,
    MIN(r.temp_c) AS minimum_temp_c,
    ROUND(AVG(r.temp_c), 2) AS average_temp_c,
    MAX(r.temp_c) AS maximum_temp_c
FROM telemetry_readings AS r
JOIN devices AS d ON d.device_id = r.device_id
GROUP BY d.device_type, bucket_start_utc
ORDER BY d.device_type, bucket_start_utc;


-- 4. Compare total reported inserts with rows actually stored
WITH reported AS (
    SELECT source_file, SUM(rows_inserted) AS reported_rows
    FROM ingestion_runs
    GROUP BY source_file
),
persisted AS (
    SELECT source_file, COUNT(*) AS actual_rows
    FROM telemetry_readings
    GROUP BY source_file
)
SELECT
    reported.source_file,
    COALESCE(persisted.actual_rows, 0) AS actual_rows,
    reported.reported_rows,
    COALESCE(persisted.actual_rows, 0) - reported.reported_rows AS discrepancy
FROM reported
LEFT JOIN persisted ON persisted.source_file = reported.source_file
ORDER BY reported.source_file;
