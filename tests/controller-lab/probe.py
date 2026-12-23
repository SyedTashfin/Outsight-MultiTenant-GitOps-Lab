"""Controlled synthetic traffic to the actual stable and candidate Services."""

import json
import threading
import time
import urllib.error
import urllib.request


def probe(service):
    while True:
        t = time.time()
        record = {"time": t, "service": service}
        try:
            with urllib.request.urlopen(f"http://demo-api-{service}:8000/", timeout=1) as r:
                body = json.load(r)
                record.update(status=r.status, version=body["version"], tenant=body["tenant"])
        except urllib.error.HTTPError as e:
            record.update(status=e.code)
        except Exception as e:
            record.update(status=0, error=type(e).__name__)
        print(json.dumps(record), flush=True)
        time.sleep(max(0, 0.3 - (time.time() - t)))


for name in ("stable", "candidate"):
    threading.Thread(target=probe, args=(name,), daemon=True).start()
while True:
    time.sleep(60)
