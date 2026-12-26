# TenantRollout

Multi-tenant GitOps release-safety lab

![Multi-Tenant GitOps Delivery Lab — CI, GitOps, Argo CD, Prometheus gates, and rollback](assets/linkedin-featured-cover.png)

A failed canary should not interrupt healthy traffic. This lab demonstrates how a shared Kubernetes platform can qualify a release for two distinct tenant policies, reject an unhealthy candidate, and recover the last reviewed revision.

> **Scope:** this is a lab, not a live enterprise platform. It demonstrates a reproducible delivery and operations model without claiming production traffic, uptime, MTTR, or hard tenant isolation.

**[Release review product](https://syedtashfin.github.io/Outsight-MultiTenant-GitOps-Lab/) · [Open interactive review](https://syedtashfin.github.io/Outsight-MultiTenant-GitOps-Lab/demo/) · [Architecture and trust boundaries](docs/RELEASE_REVIEW.md)**

**Candidate policy evidence:** [isolated source branch at a pinned commit](https://github.com/SyedTashfin/Outsight-MultiTenant-GitOps-Lab/tree/fd39327a005d5bae7a9281791ca17848d8df70d3), with 152 verified synthetic PromQL assertions, a local reproducible report and no change to `main`'s chart. The original gate fails parsing; the scalar-type-only repaired counterfactual exposes missing-evidence and sparse-traffic failures. This is the separate offline policy test.

**Controller lifecycle evidence:** [30/30 real checks in disposable Kubernetes](docs/CONTROLLER_LIFECYCLE.md), including healthy promotion, actual candidate rejection, 271 successful stable HTTP probes during the bad-release window, Git revert and bidirectional tenant network/RBAC checks. No production cluster or main deployment chart changed.

**Flagship case study:** [architecture, design decisions, and verification evidence](https://syedtashfin.com/case-studies/cicd-gitops-multitenant-kubernetes-saas)

## Try it

1. **Start in your browser:** [Open the release review](https://syedtashfin.github.io/Outsight-MultiTenant-GitOps-Lab/demo/). Inspect the fixed synthetic policy evidence and recorded controller lifecycle; no Kubernetes or sign-in required.
2. **Verify the repository locally:** run the commands below with Python 3.11 and Helm 3.16.4. No cluster or publication credentials are needed.
3. **Explore the architecture:** read [architecture](docs/ARCHITECTURE.md), [release review boundaries](docs/RELEASE_REVIEW.md), and the [disposable controller lifecycle](docs/CONTROLLER_LIFECYCLE.md).

```bash
git clone https://github.com/SyedTashfin/Outsight-MultiTenant-GitOps-Lab.git
cd Outsight-MultiTenant-GitOps-Lab
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
make check
```

To run only the example API, without a cluster:

```bash
TENANT_NAME=local uvicorn app.main:app --host 127.0.0.1 --port 8000
# In another terminal:
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:8000/metrics
```

This repository demonstrates the full operating loop:

- Read-only CI (lint, tests, Helm render and tenant contract checks)
- Explicit manual image publication and separately reviewed GitOps promotion
- Argo CD reconciliation into tenant namespaces
- Argo Rollouts progressive delivery with Prometheus analysis
- Observability with Prometheus, Grafana, Loki, and Promtail

The architecture separates release qualification from publication and promotion; the evidence is limited to the lab and independently recorded test scenarios.

## What This Project Demonstrates

- Multi-tenant Kubernetes delivery using namespace isolation (`tenant-a`, `tenant-b`)
- Helm chart reuse with per-tenant values
- Tenant personas with differentiated rollout gates and runtime guardrails
- GitHub Actions CI/CD with GHCR publishing (`linux/amd64`, `linux/arm64`)
- GitOps promotion flow via PR to tenant image tags
- Progressive delivery (canary + analysis + rollback)
- Centralized observability with tenant-level filtering

## Architecture At A Glance

```text
Developer Push / Pull Request
   |
   v
Read-only CI (lint, tests, Helm render, tenant contract)
   |  separate explicit main-branch publish dispatch
   v
GHCR unique SHA/run tag + content digest
   |
   v
GitOps PR updates charts/demo-api/tenants/*.yaml
   |
   v
Argo CD syncs chart into tenant-a / tenant-b
   |
   v
Argo Rollouts canary + AnalysisTemplate (Prometheus)
   |
   v
Prometheus/Grafana/Loki observe metrics + logs per tenant
```

## Engineering decisions and trade-offs

| Decision | Why | Limitation |
| --- | --- | --- |
| One Helm chart + tenant overlays | Keeps deployment drift small while allowing different rollout thresholds, resource and security profiles. | Shared chart errors can affect both tenants; namespace boundaries alone do not provide hard tenant isolation. |
| Argo CD reconciliation + explicit image publication and promotion PR | Separates validation, artifact creation and the decision to change deployed desired state, leaving an auditable Git revision. | Argo sync is automatic in the lab; unsafe changes to tracked values can reach the cluster, so review remains necessary. |
| Prometheus-backed canary analysis | Rejects a candidate using observed failures and latency rather than assuming a healthy deployment. | Sparse traffic and missing evidence matter; offline policy checks and real disposable controller checks are separate. Without a traffic manager, rollout weights are replica targets, not precise request percentages. |
| Central observability with tenant labels | Shares one operational view and reduces lab overhead. | Shared monitoring enlarges blast radius; production needs explicit access control, secure ingress and stronger isolation. |

## Repo Structure

- App: `app/main.py`
- Tests: `tests/test_main.py`
- Container: `Dockerfile`
- Chart: `charts/demo-api`
  - Shared baseline: `charts/demo-api/values-common.yaml`
  - Tenant overlays: `charts/demo-api/tenants/tenant-a-values.yaml`, `charts/demo-api/tenants/tenant-b-values.yaml`
- Argo CD apps: `gitops/argocd`
- Observability values: `observability/helm-values`
- Automation scripts: `scripts/`
- Infra bootstrap: `infra/terraform/`
- Docs: `docs/`

## Tenant Personas

Both tenants run the same app image but use different policy profiles. Without a traffic manager, these canary weights are desired steps rounded to available replicas, not precise measured request percentages.

- Premium (`tenant-a`):
  - canary: `10% -> pause 30s -> analysis -> 50% -> pause 60s -> analysis -> 100%`
  - stricter analysis thresholds (`maxErrorRate=0.005`, `maxP95LatencyMs=500`)
  - stronger runtime controls (replicas/resources/network policy/alerts)
- Standard (`tenant-b`):
  - canary: `20% -> pause 15s -> analysis -> 100%`
  - looser thresholds (`maxErrorRate=0.02`, `maxP95LatencyMs=1200`)
  - lower-cost runtime profile

## CI/CD Behavior

Every pull request and push to main runs [read-only CI](.github/workflows/ci.yml):
Python lint/tests, Helm lint and rendering with the same shared/tenant values order
as the two Argo CD Applications, static cross-resource tenant contract checks, and a container build/HTTP smoke test with a non-root identity, read-only filesystem, no added capabilities or image publication.
Chart, tenant-values, docs and workbench changes no longer skip validation or publish images.

Run the same checks from a local checkout with Python 3.11 and Helm 3.16.4:

```bash
python -m pip install -r requirements-dev.txt
make check
```

These checks validate rendered identities, selectors, namespace scoping, canary references,
SHA-tag references, and baseline failure-endpoint settings. The container smoke test also verifies the built image through loopback HTTP. They do **not** prove PromQL
correctness, network-policy enforcement, Kubernetes admission, or an actual rollout.

[Publish demo-api image](.github/workflows/publish-image.yml) is a separate manual workflow.
Only a confirmed `workflow_dispatch` on main can start it, after the same read-only CI.
It publishes one unique `sha-<fullsha>-<runid>-<attempt>` tag for both architectures and
reports the digest. It does not update moving tags, edit tenant values, create a PR,
or deploy. The `image-publish` environment is a boundary for owner-configured review
rules; defining the workflow does not itself configure required reviewers.

**Promotion remains a separate reviewed GitOps values PR.** Argo CD Applications point
at main and have automated sync enabled; merging chart or values changes can modify
the running lab. Never merge an unreviewed conformance candidate to main. Check the
intended image digest and the complete rendered diff before accepting a promotion.
No publication or cluster credentials are needed to run CI. All third-party Actions are pinned to full commit SHAs. Pull requests changing the static release review also run evidence and browser validation, but cannot publish Pages.

The separate **Python runtime dependency audit (advisory)** job runs pip-audit
against resolved runtime requirements. Findings and scanner failures appear in
its logs; this job is not a vulnerability-free release certification and is
not a hard gate until the baseline has been triaged. It does not scan the
entire OS image or enforce production Kubernetes admission policy.

## Historical VPS lab setup

**Do not run this against a shared or production cluster.** The current lab has automatic Argo sync and historical demo NodePorts. Prefer a disposable private cluster, review the rendered manifests, and secure monitoring access before use. The public release review runs without a cluster.

```bash
git clone https://github.com/SyedTashfin/Outsight-MultiTenant-GitOps-Lab.git
cd Outsight-MultiTenant-GitOps-Lab
export KUBECONFIG=$(pwd)/infra/terraform/kubeconfig.yaml

make rollouts-up
make gitops
make demo-compare
./scripts/verify.sh
```

`make demo-compare` prints a deterministic tenant comparison:
- rollout `setWeight` steps
- analysis args (`maxErrorRate`, `maxP95LatencyMs`)
- NetworkPolicy presence for each tenant

## Historical demo endpoints (private lab only)

The original demo supported NodePorts; do not expose these interfaces publicly. Use private port-forwarding/authenticated access and replace default credentials.

- Argo CD: `https://<vps-ip>:30443`
- Grafana: `http://<vps-ip>:30000`
- Prometheus: `http://<vps-ip>:30090`
- Loki readiness/API: `http://<vps-ip>:31000/ready`

## Credentials

### Argo CD

- Username: `admin`
- Password source:

```bash
kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d; echo
```

If login fails, the initial secret may be stale. Reset safely:

```bash
NEW_PASS='<new-strong-password>'
HASH=$(argocd account bcrypt --password "$NEW_PASS")
kubectl -n argocd patch secret argocd-secret --type merge -p "{\"stringData\":{\"admin.password\":\"$HASH\",\"admin.passwordMtime\":\"$(date -u +%FT%TZ)\"}}"
kubectl -n argocd patch secret argocd-initial-admin-secret --type merge -p "{\"stringData\":{\"password\":\"$NEW_PASS\"}}"
kubectl -n argocd rollout restart deployment argocd-server
```

### Grafana

```bash
kubectl -n observability get secret kube-prometheus-stack-grafana -o jsonpath='{.data.admin-user}' | base64 -d; echo
kubectl -n observability get secret kube-prometheus-stack-grafana -o jsonpath='{.data.admin-password}' | base64 -d; echo
```

## Tenant App Checks

Tenant app services are intentionally `ClusterIP`.

```bash
kubectl -n tenant-a port-forward svc/demo-api 18080:8000
kubectl -n tenant-b port-forward svc/demo-api 28080:8000

curl http://127.0.0.1:18080/health
curl http://127.0.0.1:18080/metrics | head
curl http://127.0.0.1:28080/health
curl http://127.0.0.1:28080/metrics | head
```

## Progressive Delivery Demo

Success path:

```bash
WAIT_SECONDS=300 TRAFFIC_SECONDS=60 make canary-success
```

Failure path (with auto-revert):

```bash
WAIT_SECONDS=300 TRAFFIC_SECONDS=60 make canary-demo
```

## Local Development (k3d)

```bash
make local-up
make local-verify
```

## Documentation Index

- `docs/CONTEXT.md` - full project context from zero
- `docs/ARCHITECTURE.md` - component-level design and tradeoffs
- `docs/RUNBOOK.md` - operational run procedures
- `docs/QUICKSTART.md` - concise command paths
- `docs/DEMO_SCRIPT.md` - demo walkthrough
- `docs/REPORT.md` - implementation summary

## Related work and links

Part of a documented engineering portfolio; every claim here is checkable against the code.

- **Case study:** [Multi-Tenant GitOps Lab — engineering case study](https://syedtashfin.com/case-studies/cicd-gitops-multitenant-kubernetes-saas)
- **Other projects:** [OpsPilot](https://github.com/SyedTashfin/OpsPilot) · [LLM Council](https://github.com/SyedTashfin/Local-Multi-LLM-Orchestrator) · [Cloud Analytics ML Pipeline](https://github.com/SyedTashfin/Cloud-Analytics-ML-Pipeline) · [Thales Video Indexing](https://github.com/SyedTashfin/Thales-optronic-video-indexing)
- **Profile:** [github.com/SyedTashfin](https://github.com/SyedTashfin) · [syedtashfin.com](https://syedtashfin.com)
- **Upstream open source:** [contribution record](https://syedtashfin.com/open-source)
