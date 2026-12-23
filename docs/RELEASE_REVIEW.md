# Release policy review

A release can look healthy simply because the telemetry you measured belongs to the
previous revision, or because nothing was measured at all. The release-review workbench
is an offline, evidence-backed way to inspect the proposed gate logic before using it.
It is not a deployment dashboard and does not connect to a Kubernetes cluster.

![Release review architecture: existing operating path and isolated candidate test path](release-review-architecture.svg)

## Why this matters

The existing lab has genuine CI history for application tests, multi-architecture
container builds, publication and promotion PRs. Its tenant overlays also render.
Those facts do not establish that a canary safely promoted or rolled back on a live
cluster. The original rendered error gate also fails PromQL parsing because an inner
`clamp_min` is given a scalar rather than an instant vector. In a separate, explicitly
counterfactual check with only that scalar type repaired, the original tenant-wide query
can accept missing evidence and dilute sparse-traffic errors: the `or vector(0)` fallback
and the denominator clamp are both unsafe. This is not a recorded historical release.

The candidate policy addresses these failure modes. The rendered policy and synthetic
Prometheus time-series assertions, not a browser simulation, determine the evidence
shown in the workbench. A successful assertion means the tool verified the expected
result for that input. It does not mean an SRE deployed, observed, or recovered a real
service.

## Trust and deployment boundaries

- The existing Argo CD applications track `main` and use automated reconciliation with
  prune/self-heal. A chart commit on `main` can alter a connected installation even
  without an image release. The candidate chart is therefore isolated on a reviewed
  branch; the static review does not modify the live chart or tenant values.
- The two tenants share an application image and have different thresholds and guardrails.
  Namespace boundaries do not constitute hard tenant isolation, and the standard tenant
  does not have the same network policy as premium.
- Replica-based canary weights are desired steps, not precise observed traffic percentages
  in a small cluster without a traffic manager. See [Argo Rollouts canary documentation](https://argo-rollouts.readthedocs.io/en/stable/features/canary/).
- Do not expose the historical lab's monitoring service NodePorts to the public internet.
  Change default credentials and use a private, authenticated access path where necessary.
  Nothing in this review needs live credentials, paid compute or API access.

## How to read the review

A reader should be able to distinguish the baseline and proposed policy, the selected
synthetic tenant and candidate revision, the required evidence volume and thresholds,
what the exact PromQL expression checks, and whether the assertion matched the declared
expectation. Missing or stale evidence is a reason to block, not to infer health.

Keep the machine-readable report with the policy and fixture revision used to generate
it. A real team can run policy conformance in CI before changing its deployment
configuration. The public workbench shows the same report rather than making up a
release timeline.

## What still requires a cluster

Helm rendering and PromQL unit tests alone do not prove Prometheus Operator label wiring,
Argo Rollouts controller execution, observed traffic distribution, production health,
or successful live promotion and rollback. Validate those separately in a disposable,
private cluster: produce candidate-targeted traffic, inspect the exact AnalysisRun
created for that revision, and confirm the controller and application state. This is a
separate deployment exercise, not a feature of the hosted review.

Primary references: [Argo Rollouts 1.7 analysis](https://argo-rollouts.readthedocs.io/en/release-1.7/features/analysis/),
[Argo CD automated sync](https://argo-cd.readthedocs.io/en/stable/user-guide/auto_sync/),
[Prometheus rule unit testing](https://prometheus.io/docs/prometheus/latest/configuration/unit_testing_rules/).
