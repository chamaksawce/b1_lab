import json
import sqlite3
from datetime import datetime, timezone


DATABASE = "data/telemetry.db"
CLEAN_FILE = "data/clean/clean_records.jsonl"
REJECTED_FILE = "data/quarantine/rejected.jsonl"


def count_jsonl_lines(path):
    try:
        with open(path, "r", encoding="utf-8") as file:
            return sum(1 for line in file if line.strip())
    except FileNotFoundError:
        return 0


def main():
    with open(CLEAN_FILE, "r", encoding="utf-8") as file:
        records = [json.loads(line) for line in file if line.strip()]

    quarantined = count_jsonl_lines(REJECTED_FILE)

    connection = sqlite3.connect(DATABASE)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")

        with open("sql/schema.sql", "r", encoding="utf-8") as file:
            connection.executescript(file.read())

        connection.execute("BEGIN IMMEDIATE")
        inserted = 0

        for record in records:
            device_type = record["source_type"]
            location = "Paris" if device_type == "ESP32_API" else "Local"

            connection.execute(
                """
                INSERT INTO devices (device_id, device_type, location, first_seen_utc)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    first_seen_utc = MIN(
                        devices.first_seen_utc, excluded.first_seen_utc
                    )
                """,
                (
                    record["device_id"],
                    device_type,
                    location,
                    record["timestamp_utc"],
                ),
            )

            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO telemetry_readings
                    (record_hash, device_id, timestamp_utc, temp_c,
                     humidity_pct, status, source_file)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["record_hash"],
                    record["device_id"],
                    record["timestamp_utc"],
                    record["temp_c"],
                    record["humidity_pct"],
                    record["status"],
                    "clean_records.jsonl",
                ),
            )
            inserted += cursor.rowcount

        connection.execute(
            """
            INSERT INTO ingestion_runs
                (started_at_utc, source_file, rows_read, rows_inserted,
                 rows_quarantined, exit_status)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "clean_records.jsonl",
                len(records),
                inserted,
                quarantined,
                0,
            ),
        )

        connection.commit()
        print(f"Loaded {inserted} new readings; {len(records) - inserted} were already present.")
        print(f"Quarantined records: {quarantined}")

    except Exception as error:
        connection.rollback()
        print(f"Database load failed; transaction rolled back: {error}")
        return 1
    finally:
        connection.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
