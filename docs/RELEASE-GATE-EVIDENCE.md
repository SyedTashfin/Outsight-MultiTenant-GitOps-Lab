# Candidate-specific release gate (local verification)

**Candidate branch only; not a deployed change.** Both existing Argo applications track `main` with automatic synchronization. Do not merge this chart change to `main` until a deliberate rollout and rollback plan is approved. No cluster, registry, port-forward, or GitOps promotion is used by this test.

## What the corrected policy checks

The Argo Rollouts inline analysis passes `podTemplateHashValue: Latest` into its AnalysisTemplate. The ServiceMonitor explicitly relabels the discovered pod template hash (`__meta_kubernetes_pod_label_rollouts_pod_template_hash`), Helm instance, and namespace onto scraped series. `honorLabels: false` prevents application labels from overriding target identity. Each query also matches the tenant from the selected Service. References: [Argo analysis arguments](https://argoproj.github.io/argo-rollouts/features/analysis/#analysis-template-arguments), [Prometheus Kubernetes SD metadata](https://prometheus.io/docs/prometheus/latest/configuration/configuration/#kubernetes_sd_config), [ServiceMonitor endpoint relabelings](https://prometheus-operator.dev/docs/api-reference/api/#monitoring.coreos.com/v1.Endpoint).

The 2-minute candidate workload window excludes liveness/readiness and scrape traffic (`/health` and `/metrics`). Each gate needs at least 10 estimated requests, and latency additionally needs 10 histogram observations. `increase()` extrapolates counter samples; this is a minimum evidence heuristic, not a statistically reliable SLO estimate. The window rejects stale series (last sample >45 seconds ago) rather than silently dropping a known error series. No workload, no metrics, stale samples, insufficient evidence, or invalid quantile return the failure sentinel 2. Absent 5xx series mean zero *only* if enough fresh requests exist. The remaining normalization uses the actual request rate, not a denominator clamped to 1 request per second. Normalized values ≤1 are acceptable; a value of 2 may be a genuine ratio or the unavailable-evidence sentinel, not necessarily a measured breach. Three samples at 30-second intervals with an initial 60-second evidence warm-up and zero tolerated failures are configured. These windows are intended for the lab; real service thresholds and warm-up require workload-specific calibration.

## Reproduce the actual evidence locally

Install Helm and the official Prometheus `promtool` binary (verified against v3.5.0). Run from a clone with base commit `43e8fd4f97781d99ab2b60071c08b2e45980a4dd` available:

```sh
python -m pip install -r requirements-dev.txt
helm lint charts/demo-api -f charts/demo-api/values-common.yaml -f charts/demo-api/tenants/tenant-a-values.yaml
helm lint charts/demo-api -f charts/demo-api/values-common.yaml -f charts/demo-api/tenants/tenant-b-values.yaml
python scripts/check_release_gates.py --out evidence/release-gates-v1.json
promtool test rules evidence/release-gates-fixtures-v1.yaml
```

The script validates Helm-rendered arguments/selector/relabel contracts and tests the exact resolved PromQL using synthetic time series, not a regex approximation. It verifies numeric samples *and* boolean decisions; fuzzy comparison allows one ULP for numeric results, with the boolean threshold still checked separately. It also checks that the original base query fails parsing (scalar passed to `clamp_min`). A deliberately labeled counterfactual scalar-only repair of the old query exhibits false passing for no data and denominator dilution; these are not claims about observed production behavior. The negative parse fixture is separately preserved and is deliberately expected to fail.

Generated JSON records source/provenance digests, exact resolved expressions, fixture digests, numeric expectations and verified assertion decisions, plus versions. A zero exit from the current `promtool` run is required before writing output. Synthetic candidate revision names are not actual deployed revisions. Promtool verifies exact PromQL evaluation, but not live label propagation, scheduled controller decisions, or traffic routing. The rendered ServiceMonitor is a configuration contract; live integration remains to be demonstrated in an isolated cluster. Replica-based canary percentages in this lab are approximate with one or two replicas and are not guaranteed request weights.

Existing `scripts/canary_demo.sh` and `scripts/canary_success.sh` were designed for the old permissive policy; their condition overrides no longer affect the corrected policy. Do not run these scripts against the current candidate before updating them to target the current candidate, generate real application requests, verify the corresponding AnalysisRun, and restore known-good state without delete/recreate. A live demonstration is explicitly outside this evidence package.

## Candidate-only CI reproducibility

The `Candidate release-gate conformance` workflow runs on a future push to the exact branch `review/candidate-release-gates`. It fetches full commit history so the predecessor may be reconstructed, uses read-only repository permissions, and installs fixed official Linux AMD64 Helm v3.16.4 and promtool v3.5.0 archives after checking pinned SHA-256 values from their official release artifacts. It regenerates the JSON and both fixtures into temporary storage and requires exact byte equality with the committed files. This is a local synthetic conformance gate, not a deployment; the hosted workflow has not yet been run. The existing image publication workflow is explicitly restricted to pushes to `main`, never this branch.
