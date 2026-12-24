# Real controller lifecycle, disposable cluster

A release policy should be exercised with its actual controllers, not only simulated
queries. [Run 51468489878](https://github.com/SyedTashfin/Outsight-MultiTenant-GitOps-Lab/actions/runs/51468489878)
passed 30/30 checks on 24 December 2026 (Paris time). This is a controlled synthetic
workload on a disposable GitHub-hosted K3s cluster, not a production deployment.

| Step | Observed outcome |
|---|---|
| Baseline | Argo CD reconciled exact Git revision and four stable pod image digests |
| Healthy candidate | Candidate-scoped Prometheus AnalysisRun succeeded; four stable endpoints used the new digest |
| Bad candidate | 248 HTTP 503 responses observed; actual 5xx gate failed (normalized measurement 50, not the missing-evidence sentinel 2); previous stable hash retained |
| Stable service | 271/271 HTTP 200 responses from the healthy revision within the 81.49-second bad-release observation window; largest inter-sample gap about 0.302 s |
| Recovery | Git revert reconciled the prior healthy digest on four endpoints; the premium tenant remained on its baseline digest |
| Isolation | Both tenant-local accesses allowed; both cross-tenant network probes denied after successful DNS; restricted RBAC denied cross-tenant pods and own secrets |

The 5xx value is the policy's normalized ratio, not a percentage. Healthy probes
are bounded sampled observations, not proof of continuous uptime or load-test
performance. The synthetic four-replica standard tenant uses a 25% checkpoint;
no precise traffic-weight claim is made.

## Reproduce and inspect

- [Pinned implementation and instructions](https://github.com/SyedTashfin/Outsight-MultiTenant-GitOps-Lab/tree/ad2d132db513aac8eebd6c1a3cdebb824318be06/tests/controller-lab).
- [Workflow source](https://github.com/SyedTashfin/Outsight-MultiTenant-GitOps-Lab/blob/ad2d132db513aac8eebd6c1a3cdebb824318be06/.github/workflows/controller-lifecycle.yml).
- [Machine-readable evidence](../release-review/evidence/controller-lifecycle-v1.json)
  includes observed Git revisions, image digests, analysis values, check names and SHA-256
  hashes of the original evidence files. Download the run's retained artifact
  `isolated-controller-evidence` to verify these hashes while the artifact is available.
- Versions: K3s 1.31.6, Argo CD 2.14.11, Argo Rollouts 1.8.3, Prometheus Operator 0.80.1,
  Prometheus 3.2.1, with a private runner-local Git server and registry.

The prior run 51466750187 proved 22 checks, but failed overall: concurrent probe
logging corrupted JSON and one stable probe in the bad interval failed. A temporal
association with pod deletion motivated a fixture-only 10-second preStop drain /
30-second grace period. Atomic log writes and richer probe diagnostics were also
added. The passing run retained the strict observation criteria. This is not
proof that the drain alone resolved the failure.

No existing cluster or registry was modified. The candidate gate and fixture
changes remain isolated from main's auto-synced chart. The disposable fixture's
network policies are not a claim of hard production multitenancy. Decisions
remain deterministic; no LLM is in the release-control path.
