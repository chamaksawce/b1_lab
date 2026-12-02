                 UNTRUSTED INPUTS
  Local sensor CSV                   Remote HTTP API
         |                                  |
         v                                  v
  Read CSV file                 HTTP client + Bearer auth
         |                       Retry 429 / 503 failures
         +---------------+------------------+
                         v
               TRUST BOUNDARY
       Decode, parse, normalize, validate
                 /             \
       invalid record          valid record
            |                       |
            v                       v
  Quarantine JSONL            Clean records JSONL
            |                       |
            +---- inspect/retry     v
                                DB loader
                                   |
                                   v
                             SQLite database

Failure handling:
- Disk full: stop writing and report the failure.
- API rate limit or outage: wait and retry.
- Malformed data: quarantine it with a reason.
- SQLite lock: wait/retry or stop and report the failure.
