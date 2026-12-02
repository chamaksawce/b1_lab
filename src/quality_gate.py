import csv
import hashlib
import json
import math
import re
from datetime import datetime, timezone


SEEN = set()
CLEAN = []
REJECTED = []


def text(value):
    if value is None:
        return None
    value = str(value).strip()
    return re.sub(r"(?<=\d),(?=\d)", ".", value)


def validate_record(raw):
    source = raw.get("source_type")
    device = text(raw.get("device_id"))
    timestamp = text(raw.get("timestamp_utc"))
    status = text(raw.get("status"))

    if source == "SENSOR_CSV":
        pattern = r"S-[0-9]{2}"
    else:
        pattern = r"esp32-paris-[0-9]{2}"

    if not device or not re.fullmatch(pattern, device):
        return False, None, ("BAD_DEVICE_ID", f"Invalid device_id: {device!r}")

    if not timestamp or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", timestamp
    ):
        return False, None, ("BAD_TIMESTAMP", f"Not strict UTC ISO-8601: {timestamp!r}")

    try:
        when = datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return False, None, ("BAD_TIMESTAMP", f"Invalid date/time: {timestamp!r}")

    earliest = datetime(2026, 1, 1, tzinfo=timezone.utc)
    if when < earliest or when > datetime.now(timezone.utc):
        return False, None, ("TIMESTAMP_OUT_OF_RANGE", f"Timestamp outside allowed range: {timestamp}")

    numbers = []
    for field, low, high in (
        ("temp_c", -40.0, 85.0),
        ("humidity_pct", 0.0, 100.0),
    ):
        value = text(raw.get(field))
        try:
            number = float(value)
        except (TypeError, ValueError):
            return False, None, ("BAD_" + field.upper(), f"{field} is not a number: {value!r}")
        if not math.isfinite(number) or not low <= number <= high:
            return False, None, (field.upper() + "_OUT_OF_RANGE",
                                 f"{field}={value} outside [{low}, {high}]")
        numbers.append(number)

    if status not in {"OK", "WARN", "ERR"}:
        return False, None, ("BAD_STATUS", f"Invalid status: {status!r}")

    temp, humidity = numbers
    fingerprint = "|".join(
        (device, timestamp, format(temp, ".12g"), format(humidity, ".12g"))
    )
    record_hash = hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()

    clean = {
        "source_type": source,
        "record_id": text(raw.get("record_id")),
        "device_id": device,
        "timestamp_utc": timestamp,
        "temp_c": temp,
        "humidity_pct": humidity,
        "status": status,
        "record_hash": record_hash,
    }
    return True, clean, None


def keep_record(raw, source_file, line_number, counts):
    counts["read"] += 1
    ok, clean, error = validate_record(raw)

    if not ok:
        code, detail = error
        REJECTED.append({
            "quarantine_ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "source_file": source_file,
            "line_number": line_number,
            "error_code": code,
            "error_detail": detail,
            "raw_payload": raw,
        })
        counts["rejected"] += 1
    elif clean["record_hash"] in SEEN:
        counts["duplicates"] += 1
    else:
        SEEN.add(clean["record_hash"])
        CLEAN.append(clean)


def read_csv_file(path):
    counts = {"read": 0, "rejected": 0, "duplicates": 0}
    with open(path, "r", encoding="utf-8", errors="strict", newline="") as file:
        first_line = file.readline()
        file.seek(0)
        delimiter = ";" if first_line.count(";") > first_line.count(",") else ","
        has_header = any(
            name in first_line.lower()
            for name in ("sensor_id", "timestamp_utc", "timestamp", "temp_c")
        )

        reader = csv.reader(file, delimiter=delimiter, strict=True)
        if has_header:
            headers = [text(name) or "" for name in next(reader)]
            start_line = 2
        else:
            headers = ["device_id", "timestamp_utc", "temp_c", "humidity_pct", "status"]
            start_line = 1

        for line_number, row in enumerate(reader, start=start_line):
            if len(row) != len(headers):
                keep_record(
                    {"source_type": "SENSOR_CSV"},
                    path.split("/")[-1],
                    line_number,
                    counts,
                )
                continue

            fields = dict(zip(headers, row))
            raw = {
                "source_type": "SENSOR_CSV",
                "record_id": f"{path.split('/')[-1]}:{line_number}",
                "device_id": fields.get("sensor_id", fields.get("device_id")),
                "timestamp_utc": fields.get("timestamp_utc", fields.get("timestamp")),
                "temp_c": fields.get("temp_c"),
                "humidity_pct": fields.get("humidity_pct", fields.get("humidity")),
                "status": fields.get("status"),
            }
            keep_record(raw, path.split("/")[-1], line_number, counts)

    return counts


def read_api_file(path):
    counts = {"read": 0, "rejected": 0, "duplicates": 0}
    with open(path, "r", encoding="utf-8", errors="strict") as file:
        events = json.load(file)

    for number, event in enumerate(events, start=1):
        readings = {}
        for reading in event.get("readings", []):
            if isinstance(reading, dict):
                readings[reading.get("metric")] = reading.get("val")

        if event.get("status") in {"OK", "WARN", "ERR"}:
            status = event["status"]
        elif event.get("last_error"):
            status = "ERR"
        elif event.get("active") is False:
            status = "WARN"
        else:
            status = "OK"

        raw = {
            "source_type": "ESP32_API",
            "record_id": event.get("event_id"),
            "device_id": event.get("device_id"),
            "timestamp_utc": event.get("timestamp"),
            "temp_c": readings.get("temp"),
            "humidity_pct": readings.get("humidity"),
            "status": status,
        }
        keep_record(raw, path.split("/")[-1], number, counts)

    return counts


def main():
    files = (
        "data/raw/raw_telemetry.csv",
        "data/raw/daemon_burst.csv",
        "data/raw/harvested_api.json",
    )
    summaries = []

    for path in files:
        if path.endswith(".json"):
            counts = read_api_file(path)
        else:
            counts = read_csv_file(path)
        counts["file"] = path
        summaries.append(counts)

    with open("data/clean/clean_records.jsonl", "w", encoding="utf-8") as file:
        for record in CLEAN:
            file.write(json.dumps(record) + "\n")

    with open("data/quarantine/rejected.jsonl", "w", encoding="utf-8") as file:
        for record in REJECTED:
            file.write(json.dumps(record) + "\n")

    circuit_open = False
    for result in summaries:
        total = result["read"]
        rate = result["rejected"] / total if total else 0
        print(
            f"{result['file']}: read={total}, rejected={result['rejected']}, "
            f"duplicates={result['duplicates']}, rejected_rate={rate:.1%}"
        )
        if rate > 0.25:
            circuit_open = True

    print(f"Clean records: {len(CLEAN)}")
    print(f"Quarantined records: {len(REJECTED)}")

    if circuit_open:
        print("DATA_QUALITY_CIRCUIT_OPEN")
        return 5
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
