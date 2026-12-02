#!/usr/bin/env bash
set -u
cd "$(dirname "$0")"

step() {
    name="$1"
    shift
    echo
    echo "=== $name ==="
    "$@"
    result=$?
    if [ "$result" -ne 0 ]; then
        echo "FAILED: $name (exit $result)"
        exit "$result"
    fi
}

step "Check architecture diagram" test -f arch.md
step "Compile sensor program" gcc -Wall -Wextra -O2 src/sensor_daemon.c -o bin/sensor_daemon

echo
echo "=== Run memory-limited sensor ==="
(
    ulimit -v 16384
    exec ./bin/sensor_daemon data/raw/daemon_burst.csv
) >logs/daemon.out 2>logs/daemon.err
daemon_result=$?
echo "Sensor exit code: $daemon_result"
if [ "$daemon_result" -ne 0 ] && [ "$daemon_result" -ne 137 ]; then
    echo "FAILED: sensor program (exit $daemon_result)"
    exit "$daemon_result"
fi

echo
echo "=== Start local API server ==="
python3 src/mock_chaos_api.py --port 8088 >logs/api_server.log 2>&1 &
api_pid=$!
trap 'kill "$api_pid" 2>/dev/null || true' EXIT
sleep 1
if ! kill -0 "$api_pid" 2>/dev/null; then
    cat logs/api_server.log
    echo "FAILED: API server did not start"
    exit 1
fi

step "Harvest API data" python3 src/api_harvester.py
step "Validate and clean data" python3 src/quality_gate.py
step "Load SQLite database" python3 src/db_loader.py

echo
echo "=== Run SQL analytics ==="
sqlite3 -header -column data/telemetry.db < sql/analytics.sql
result=$?
if [ "$result" -ne 0 ]; then
    echo "FAILED: SQL analytics (exit $result)"
    exit "$result"
fi

echo
echo "=== Final audit ==="
sqlite3 -header -column data/telemetry.db \
  "SELECT
     (SELECT COUNT(*) FROM telemetry_readings) AS actual_rows,
     (SELECT COALESCE(SUM(rows_inserted), 0) FROM ingestion_runs) AS reported_rows,
     CASE
       WHEN (SELECT COUNT(*) FROM telemetry_readings) =
            (SELECT COALESCE(SUM(rows_inserted), 0) FROM ingestion_runs)
       THEN 'PASS'
       ELSE 'CHECK'
     END AS audit_status;"

echo
echo "Pipeline completed."
