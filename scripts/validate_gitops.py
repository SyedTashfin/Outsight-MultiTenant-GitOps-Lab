"""Lint and render the two Argo application contracts locally, never contacting a cluster."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CHART = ROOT / "charts/demo-api"
TENANTS = ("tenant-a", "tenant-b")
PINNED_TAG = re.compile(r"sha-(?:[0-9a-f]{7,40})(?:-[0-9]+-[0-9]+)?")


class ContractError(ValueError):
    """Rendered manifests violate the static contract."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ContractError(message)


def render(tenant: str) -> list[dict]:
    require(tenant in TENANTS, "Unknown tenant")
    application = yaml.safe_load(
        (ROOT / f"gitops/argocd/{tenant}-app.yaml").read_text(encoding="utf-8")
    )
    spec = application["spec"]
    require(application["kind"] == "Application", f"{tenant}: expected Application")
    require(application["metadata"]["name"] == f"demo-api-{tenant}",
            f"{tenant}: unexpected release name")
    require(spec["destination"] == {
        "server": "https://kubernetes.default.svc", "namespace": tenant,
    }, f"{tenant}: destination mismatch")
    source = spec["source"]
    require(source["repoURL"] ==
            "https://github.com/SyedTashfin/Outsight-MultiTenant-GitOps-Lab.git",
            f"{tenant}: source repository changed")
    require(source["targetRevision"] == "main", f"{tenant}: target revision changed")
    require(source["path"] == "charts/demo-api", f"{tenant}: chart path changed")
    require(set(source["helm"]) == {"valueFiles"},
            f"{tenant}: unsupported Helm overrides; review renderer before changing")
    files = source["helm"]["valueFiles"]
    require(files == ["values-common.yaml", f"tenants/{tenant}-values.yaml"],
            f"{tenant}: require shared then tenant values")
    values = [arg for path in files for arg in ("-f", str(CHART / path))]
    subprocess.run(["helm", "lint", str(CHART), *values], check=True, timeout=60)
    result = subprocess.run(
        ["helm", "template", application["metadata"]["name"], str(CHART),
         "--namespace", tenant, *values],
        check=True, timeout=60, capture_output=True, text=True,
    )
    return [document for document in yaml.safe_load_all(result.stdout) if document]


def validate(tenant: str, documents: list[dict]) -> dict:
    by_kind: dict[str, list[dict]] = {}
    seen = set()
    allowed_kinds = {
        "AnalysisTemplate", "Rollout", "Service", "ServiceMonitor", "PrometheusRule",
        "PodDisruptionBudget", "NetworkPolicy", "Role", "RoleBinding", "ServiceAccount",
    }
    for doc in documents:
        require(doc["kind"] in allowed_kinds, f"{tenant}: unreviewed resource kind")
        metadata = doc["metadata"]
        identity = (doc["kind"], metadata["name"])
        require(identity not in seen, f"{tenant}: duplicate resource identity")
        seen.add(identity)
        by_kind.setdefault(doc["kind"], []).append(doc)
        require(metadata.get("namespace", tenant) == tenant, f"{tenant}: namespace escape")
        require(metadata.get("labels", {}).get("tenant") == tenant,
                f"{tenant}: resource identity mismatch")

    def only(kind: str) -> dict:
        found = by_kind.get(kind, [])
        require(len(found) == 1, f"{tenant}: expected exactly one {kind}")
        return found[0]["spec"]

    rollout = only("Rollout")
    service = only("Service")
    monitor = only("ServiceMonitor")
    analysis = only("AnalysisTemplate")
    pdb = only("PodDisruptionBudget")
    only("PrometheusRule")
    pods = rollout["template"]["metadata"]["labels"]
    selector = rollout["selector"]["matchLabels"]
    require(bool(selector) and all(pods.get(k) == v for k, v in selector.items()),
            f"{tenant}: rollout selector does not match pod")
    require(pods["tenant"] == tenant, f"{tenant}: wrong pod tenant")
    require(service["selector"] == selector, f"{tenant}: service selector drift")
    require(pdb["selector"]["matchLabels"] == selector, f"{tenant}: PDB selector drift")
    require(monitor["selector"]["matchLabels"] == selector, f"{tenant}: monitor selector drift")
    require(monitor["namespaceSelector"]["matchNames"] == [tenant],
            f"{tenant}: monitor namespace escape")
    require(service["type"] == "ClusterIP", f"{tenant}: external service not expected")
    container = rollout["template"]["spec"]["containers"][0]
    env = {item["name"]: item.get("value") for item in container["env"]}
    require(env.get("TENANT_NAME") == tenant, f"{tenant}: environment identity mismatch")
    require(env.get("ENABLE_DEMO_FAILURE_ENDPOINT") == "false",
            f"{tenant}: demo failure endpoint enabled in baseline")
    repository, tag = container["image"].rsplit(":", 1)
    require(repository == "ghcr.io/syedtashfin/outsight-multitenant-gitops-lab/demo-api",
            f"{tenant}: unexpected image repository")
    require(bool(PINNED_TAG.fullmatch(tag)), f"{tenant}: image must use a pinned SHA tag")
    steps = rollout["strategy"]["canary"]["steps"]
    weights = [step["setWeight"] for step in steps if "setWeight" in step]
    require(bool(weights) and weights == sorted(set(weights)) and weights[-1] == 100
            and all(type(weight) is int and 0 <= weight <= 100 for weight in weights),
            f"{tenant}: invalid canary progression")
    analysis_names = {d["metadata"]["name"] for d in by_kind["AnalysisTemplate"]}
    expected_args = {arg["name"] for arg in analysis["args"]}
    called = [step["analysis"] for step in steps if "analysis" in step]
    require(bool(called), f"{tenant}: no canary analysis")
    for step in called:
        require({t["templateName"] for t in step["templates"]} == analysis_names,
                f"{tenant}: analysis template reference mismatch")
        args = {a["name"]: a.get("value") for a in step["args"]}
        require(set(args) == expected_args and args["tenant"] == tenant
                and args["namespace"] == tenant, f"{tenant}: analysis argument mismatch")
    if tenant == "tenant-a":
        network = only("NetworkPolicy")
        require(network["podSelector"]["matchLabels"] == selector,
                f"{tenant}: network policy selector drift")
        require(set(network["policyTypes"]) == {"Ingress", "Egress"},
                f"{tenant}: missing premium traffic direction")
    return {
        "tenant": tenant,
        "resources": len(documents),
        "replicas": rollout["replicas"],
        "canary_weights": weights,
        "image": container["image"],
        "network_policy": bool(by_kind.get("NetworkPolicy")),
    }


def main() -> None:
    report = [validate(tenant, render(tenant)) for tenant in TENANTS]
    print(json.dumps({
        "scope": "static Helm render checks; no Kubernetes API, controller or traffic test",
        "tenants": report,
    }, indent=2))


if __name__ == "__main__":
    main()
