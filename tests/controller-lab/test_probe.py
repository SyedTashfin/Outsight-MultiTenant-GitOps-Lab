"""Regression for concurrently emitted probe records; no network or Kubernetes."""

import io
import json
import threading
import time
import unittest
from unittest.mock import patch

import probe


class SlowOutput(io.StringIO):
    def write(self, text):
        # Expose content/newline and other concurrent write interleaving.
        for ch in text:
            super().write(ch)
            time.sleep(0)
        return len(text)


class ProbeOutputTest(unittest.TestCase):
    def test_two_threads_emit_complete_distinct_json_lines(self):
        sink = SlowOutput()

        def produce(service):
            for i in range(50):
                probe.emit({"service": service, "seq": i})

        with patch.object(probe.sys, "stdout", sink):
            threads = [
                threading.Thread(target=produce, args=(service,))
                for service in ("stable", "candidate")
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        rows = [json.loads(line) for line in sink.getvalue().splitlines()]
        self.assertEqual(len(rows), 100)
        self.assertEqual(
            {(r["service"], r["seq"]) for r in rows},
            {(s, i) for s in ("stable", "candidate") for i in range(50)},
        )


if __name__ == "__main__":
    unittest.main()
