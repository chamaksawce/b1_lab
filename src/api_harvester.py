import argparse
import json
import random
import time
import urllib.error
import urllib.parse
import urllib.request


def log(message):
    with open("logs/harvester.log", "a", encoding="utf-8") as file:
        file.write(message + "\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8088/v1/events")
    parser.add_argument("--token", default="b1-token")
    parser.add_argument("--limit", type=int, default=25)
    args = parser.parse_args()

    all_events = []
    page = 1

    while True:
        strict = False
        retries_503 = 0

        while True:
            query = {"page": page, "limit": args.limit}
            if strict:
                query["strict"] = 1

            url = args.url + "?" + urllib.parse.urlencode(query)
            request = urllib.request.Request(
                url,
                headers={"Authorization": "Bearer " + args.token}
            )

            try:
                response = urllib.request.urlopen(request, timeout=10)
                status = response.status
                headers = response.headers
                body = response.read()
                response.close()
            except urllib.error.HTTPError as error:
                status = error.code
                headers = error.headers
                body = error.read()
            except urllib.error.URLError as error:
                log(f"Page {page}: connection error: {error}")
                return 4

            if status == 401:
                log(f"Page {page}: HTTP 401; headers={dict(headers)}")
                print("Authentication failed. Check the token.")
                return 3

            if status == 429:
                delay = float(headers.get("Retry-After", "1"))
                log(f"Page {page}: HTTP 429; waiting {delay}s")
                time.sleep(delay)
                continue

            if status == 503:
                log(f"Page {page}: HTTP 503; headers={dict(headers)}")
                retries_503 += 1
                if retries_503 > 4:
                    print("Too many 503 errors.")
                    return 4
                delay = min(2 ** (retries_503 - 1), 8) + random.random()
                time.sleep(delay)
                continue

            if status != 200:
                log(f"Page {page}: HTTP {status}; headers={dict(headers)}")
                print(f"Unexpected HTTP status: {status}")
                return 4

            text = body.decode("utf-8", errors="replace")
            try:
                result = json.loads(text)
            except json.JSONDecodeError as error:
                byte_offset = len(text[:error.pos].encode("utf-8"))
                log(
                    f"Page {page}: HTTP {status}; headers={dict(headers)}; "
                    f"JSON error byte offset={byte_offset}; body={body!r}"
                )
                if not strict:
                    print(f"Broken JSON on page {page}; retrying with strict=1.")
                    strict = True
                    continue
                print(f"Page {page} still has broken JSON.")
                return 4

            events = result.get("events", [])
            if not events:
                with open("data/raw/harvested_api.json", "w", encoding="utf-8") as file:
                    json.dump(all_events, file, indent=2)
                print(f"Saved {len(all_events)} events.")
                return 0

            all_events.extend(events)
            print(f"Downloaded page {page}: {len(events)} events.")
            break

        page += 1


if __name__ == "__main__":
    raise SystemExit(main())
