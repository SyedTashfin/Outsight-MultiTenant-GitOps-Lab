# Disposable controller lifecycle experiment

This branch-only GitHub Actions experiment runs real Argo CD 2.14.11, Argo
Rollouts 1.8.3, a K3s 1.31.6 cluster with its network-policy controller, and
minimal Prometheus Operator 0.80.1 and Prometheus 3.2.1 (same versions as kube-prometheus-stack 69.8.2). It creates a new local
registry and private Git server on the runner. No existing Kubernetes context,
public registry, cloud credentials, external deployment or repository write
token is used.

The chart is extracted from the pinned candidate gate commit
`fd39327a005d5bae7a9281791ca17848d8df70d3`. The fixture adapter changes only
image digest binding, stable/candidate probe services, restricted pod settings,
tenant-B network isolation, a 10-second preStop drain / 30-second termination grace period,
and replica/checkpoint settings. Tenant B intentionally
uses four replicas with a 25% checkpoint to avoid a rounded-zero one-replica
canary. PromQL is unchanged. The FastAPI fixture uses the real application
middleware and injects a controlled root-endpoint 503 in the bad image. It is
not customer traffic or production evidence.

The preceding real run 51466750187 proved the healthy and bad release gates,
but failed when concurrent probe writers interleaved JSON lines. Separately,
five post-startup stable probe errors were observed within about 0.2–1.1s of
stable pod deletions; the exact transport failure was not recorded. The fixture
drain is a targeted response to that temporal association, not proof of cause.
The test records endpoint conditions, request errors and responding pod IDs
and continues to require zero failed samples in the bad-release window.

Acceptance criteria (observed, not simulated):

- Initial Argo reconciles a local Git commit with a registry digest.
- A healthy new image commit promotes after a real candidate-hash AnalysisRun.
- A bad image commit is rejected by an actual non-sentinel 5xx gate measurement;
  stable service receives only successful healthy-version responses in the
  recorded interval (bounded probes, not a continuous availability guarantee).
- A Git revert restores desired and observed running digest; no direct rollout
  mutation or deletion is used for recovery.
- Tenant-local service/DNS access works; cross-tenant access fails in both
  directions and tenant RBAC cannot read another tenant or its own secrets.
- Evidence captures controller objects, synthetic traffic logs, digest IDs,
  actual checks and completeness. No passing result until every check executes.
- The current live chart and Argo applications are untouched. No claim of
  production readiness, precise routed weights, or full hostile-tenant isolation.

The test is intentionally branch-scoped: `.github/workflows/controller-lifecycle.yml`.
Do not use the historical VPS bootstrap or change the current main chart to run
this experiment. On a hosted runner the isolated environment is deleted at exit.
