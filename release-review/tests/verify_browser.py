"""Browser verification; run with Python Playwright and installed Chromium."""

import functools
import http.server
import json
import os
import threading
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(QuietHandler, directory=str(ROOT))
        )
        cls.thread = threading.Thread(target=cls.http.serve_forever, daemon=True)
        cls.thread.start()
        cls.origin = "http://127.0.0.1:" + str(cls.http.server_port)
        cls.playwright = sync_playwright().start()
        path = os.environ.get("CHROME_EXECUTABLE")
        cls.browser = cls.playwright.chromium.launch(**({"executable_path": path} if path else {}))

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()
        cls.http.shutdown()
        cls.http.server_close()

    def test_responsive_real_report(self):
        for width in (320, 390, 1440):
            with self.subTest(width=width):
                page = self.browser.new_page(viewport={"width": width, "height": 900})
                errors = []
                requests = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on("request", lambda r: requests.append(r.url))
                page.goto(self.origin + "/")
                page.wait_for_selector("#landing-preview a")
                self.assertIn(
                    "30/30 controller checks passed", page.locator("#controller-proof").inner_text()
                )
                self.assertIn("271/271", page.locator("#controller-proof").inner_text())
                self.assertEqual(page.locator("#controller-proof a").first.get_attribute("href"),
                                 "evidence/controller-lifecycle-v1.json")
                self.assertIn("No evidence", page.locator("#landing-preview").inner_text())
                self.assertIn(
                    "No candidate telemetry", page.locator("#landing-preview").inner_text()
                )
                self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                page.locator("#landing-preview a").click()
                page.wait_for_selector("#detail")
                self.assertIn("Stop this candidate", page.locator("#detail").inner_text())
                page.get_by_text("Why the policy changed", exact=True).click()
                self.assertIn("Original PromQL did not parse", page.locator("#detail").inner_text())
                self.assertIn("counterfactual comparison", page.locator("#detail").inner_text())
                self.assertEqual(page.locator(".metric-grid > div").count(), 12)
                self.assertEqual(page.locator(".scenario").count(), 18)
                self.assertIn("18 cases", page.locator("#scenario-count").inner_text())
                self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                page.locator("[data-tenant='all']").click()
                self.assertEqual(page.locator(".scenario").count(), 36)
                self.assertIn("36 cases", page.locator("#scenario-count").inner_text())
                page.locator("[data-tenant='tenant-a']").click()
                self.assertEqual(page.locator(".scenario").count(), 18)
                scenario = page.locator("[data-scenario='tenant-a/healthy']")
                scenario.focus()
                page.keyboard.press("Enter")
                self.assertEqual(scenario.get_attribute("aria-expanded"), "true")
                self.assertIn(
                    "Both tested metrics permit progression", page.locator("#detail").inner_text()
                )
                self.assertIn("0.5% errors", page.locator("#detail").inner_text())
                page.get_by_text("Resolved PromQL queries", exact=True).click()
                self.assertIn(
                    "synthetic-candidate", page.locator("details[open] pre").first.inner_text()
                )
                self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                page.get_by_text("Reproduction evidence and source", exact=True).click()
                source_links = page.locator("a[href*='analysistemplate.yaml']")
                self.assertGreater(source_links.count(), 0)
                self.assertIn(
                    "/blob/fd39327a005d5bae7a9281791ca17848d8df70d3/",
                    source_links.first.get_attribute("href"),
                )
                scenario.focus()
                page.keyboard.press("Enter")
                self.assertEqual(scenario.get_attribute("aria-expanded"), "false")
                self.assertEqual(page.locator("#detail").count(), 0)
                self.assertEqual(errors, [])
                self.assertTrue(all(u.startswith(self.origin + "/") for u in requests), requests)
                page.close()

    def test_malformed_report_fails_closed(self):
        page = self.browser.new_page()
        report = json.loads((ROOT / "evidence/release-gates-v1.json").read_text())
        report["scenarios"].pop(0)
        page.route("**/release-gates-v1.json", lambda route: route.fulfill(json=report))
        page.goto(self.origin + "/demo/")
        page.wait_for_selector(".error-box")
        self.assertIn("No test result", page.locator(".error-box").inner_text())
        self.assertEqual(page.locator(".scenario").count(), 0)
        self.assertEqual(page.locator("#detail").count(), 0)
        page.close()


if __name__ == "__main__":
    unittest.main()
