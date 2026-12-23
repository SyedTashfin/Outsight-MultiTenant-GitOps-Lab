# Release review
Static evidence reviewer for the synthetic local promtool policy conformance report. It is not a production control plane and cannot change or deploy workloads.

## Run locally
Copy the authoritative report from the repository root to the published asset path if regenerating it:
```sh
cp evidence/release-gates-v1.json release-review/evidence/release-gates-v1.json
python3 -m http.server 8080 --directory release-review
```
Open http://localhost:8080. The product preview selects the recorded missing-evidence tenant-b scenario; the workbench can filter tenant profiles and inspect every scenario with both metric assertions. Report failures do not produce a mock result.

The selected fixture and resolved query are synthetic conformance evidence. The expected normalized ratio is asserted by promtool; no live measurements or historical rollout are implied. The original predecessor query parse rejection does not establish a deployed wrong pass. Its scalar-type-only repaired counterfactual is labeled separately.

## Browser checks
With Python Playwright and its Chromium browser installed:
```sh
python3 -m unittest discover -s release-review/tests -p test_browser.py -v
```
For a pre-existing Chrome installation, set `CHROME_EXECUTABLE` to its binary. Checks use a transient loopback origin, verify both desktop and mobile layouts, selection, queries, source links, same-origin-only automatic requests, and fail-closed behavior on incomplete reports.
