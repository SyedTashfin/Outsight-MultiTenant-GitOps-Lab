"""Controlled synthetic traffic to the actual stable and candidate Services."""

import json
import sys
import threading
import time
import urllib.error
import urllib.request

WRITE_LOCK = threading.Lock()


def emit(record):
    # A print() can emit the content and newline as separate writes. The
    # stable and candidate threads previously interleaved them. Keep one
    # complete JSON line per atomic, locked write.
    with WRITE_LOCK:
        sys.stdout.write(json.dumps(record) + "\n")
        sys.stdout.flush()


def probe(service):
    while True:
        t = time.time()
        record = {"time": t, "service": service}
        try:
            with urllib.request.urlopen(f"http://demo-api-{service}:8000/", timeout=1) as r:
                body = json.load(r)
                record.update(
                    status=r.status,
                    version=body["version"],
                    tenant=body["tenant"],
                    pod=body.get("pod"),
                )
        except urllib.error.HTTPError as e:
            record.update(status=e.code)
        except urllib.error.URLError as e:
            record.update(
                status=0,
                error=type(e).__name__,
                reason=type(e.reason).__name__,
                detail=str(e.reason)[:200],
                errno=getattr(e.reason, "errno", None),
            )
        except Exception as e:
            record.update(status=0, error=type(e).__name__, detail=str(e)[:200])
        record["completed"] = time.time()
        emit(record)
        time.sleep(max(0, 0.3 - (time.time() - t)))


if __name__ == "__main__":
    for name in ("stable", "candidate"):
        threading.Thread(target=probe, args=(name,), daemon=True).start()
    while True:
        time.sleep(60)
