"""Validate the built container over loopback HTTP; never deploy or publish it."""
import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import urlopen


def get(path: str) -> tuple[int, bytes]:
    try:
        with urlopen(f"http://127.0.0.1:18080{path}", timeout=2) as response:
            return response.status, response.read()
    except HTTPError as exc:
        return exc.code, exc.read()


def main() -> None:
    for _ in range(30):
        try:
            status, data = get("/health")
            if status == 200 and json.loads(data) == {"status": "ok", "tenant": "ci"}:
                break
        except (URLError, TimeoutError, ValueError):
            pass
        time.sleep(1)
    else:
        raise SystemExit("Container did not become healthy with the expected tenant")
    status, data = get("/")
    assert status == 200 and json.loads(data)["tenant"] == "ci"
    status, data = get("/metrics")
    assert status == 200 and b"http_requests_total" in data
    assert get("/fail")[0] == 404, "failure injection must remain disabled by default"
    print("Container smoke test: health, tenant identity, metrics, and disabled failure injection")


if __name__ == "__main__":
    main()
