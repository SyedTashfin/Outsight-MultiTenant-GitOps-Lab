"""Regression tests for workflow trust boundaries and local tenant contracts."""
from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from scripts.validate_gitops import ContractError, render, validate

ROOT = Path(__file__).resolve().parents[1]


def workflow(name):
    return yaml.safe_load((ROOT / ".github/workflows" / name).read_text())


def test_ci_runs_on_every_pr_and_main_without_publish_permissions():
    data = workflow("ci.yml")
    assert data["on"] == {
        "pull_request": None, "push": {"branches": ["main"]}, "workflow_call": None,
    }
    assert data["permissions"] == {"contents": "read"}
    assert set(data["jobs"]) == {"test"}
    job = data["jobs"]["test"]
    assert "permissions" not in job
    assert "if" not in job
    steps = job["steps"]
    runs = {step["run"] for step in steps if "run" in step}
    assert {"ruff check .", "pytest -q", "python scripts/validate_gitops.py"} <= runs
    actions = [step["uses"] for step in steps if "uses" in step]
    assert set(actions) == {
        "actions/checkout@v4", "actions/setup-python@v5", "azure/setup-helm@v4",
    }
    assert steps[0]["with"]["persist-credentials"] is False


def test_publish_is_explicit_main_only_and_has_no_promotion_permissions():
    data = workflow("publish-image.yml")
    assert set(data["on"]) == {"workflow_dispatch"}
    confirm = data["on"]["workflow_dispatch"]["inputs"]["confirm_publish"]
    assert confirm["required"] is True and confirm["default"] is False
    assert confirm["type"] == "boolean"
    assert data["permissions"] == {"contents": "read"}
    guard = ("github.event_name == 'workflow_dispatch' && "
             "github.ref == 'refs/heads/main' && inputs.confirm_publish == true")
    verify, publish = data["jobs"]["verify"], data["jobs"]["publish"]
    assert verify["if"] == publish["if"] == guard
    assert verify["uses"] == "./.github/workflows/ci.yml"
    assert verify["permissions"] == {"contents": "read"}
    assert publish["needs"] == "verify"
    assert publish["permissions"] == {"contents": "read", "packages": "write"}
    assert publish["environment"] == "image-publish"
    steps = publish["steps"]
    assert steps[0]["with"] == {
        "ref": "${{ github.sha }}", "persist-credentials": False,
    }
    push = next(step for step in steps if step.get("uses") == "docker/build-push-action@v6")
    assert push["with"]["tags"] == "${{ env.IMAGE_REPO }}:${{ env.IMAGE_TAG }}"
    assert push["with"]["push"] is True
    assert "GITHUB_SHA" in steps[1]["run"] and "GITHUB_RUN_ID" in steps[1]["run"]
    assert "GITHUB_RUN_ATTEMPT" in steps[1]["run"]
    assert all("create-pull-request" not in step.get("uses", "") for step in steps)
    assert all("git push" not in step.get("run", "") for step in steps)
    assert all("charts/" not in step.get("run", "") for step in steps)
    assert all("kubectl" not in step.get("run", "") for step in steps)


@pytest.fixture(scope="module", params=["tenant-a", "tenant-b"])
def manifests(request):
    return request.param, render(request.param)


def resource(documents, kind):
    return next(d for d in documents if d["kind"] == kind)


def test_current_argo_configuration_contract(manifests):
    tenant, documents = manifests
    report = validate(tenant, documents)
    assert report["tenant"] == tenant
    assert report["resources"] > 5
    assert report["canary_weights"][-1] == 100
    assert report["image"].startswith("ghcr.io/")
    assert report["network_policy"] is (tenant == "tenant-a")


@pytest.mark.parametrize("change", ["namespace", "selector", "monitor", "tag", "identity",
                                    "analysis", "demo_failure", "scope"])
def test_rendered_contract_rejects_bad_changes(manifests, change):
    tenant, originals = manifests
    documents = deepcopy(originals)
    rollout = resource(documents, "Rollout")["spec"]
    container = rollout["template"]["spec"]["containers"][0]
    if change == "scope":
        documents.append({
            "kind": "ClusterRoleBinding",
            "metadata": {"name": "unreviewed", "labels": {"tenant": tenant}},
        })
    elif change == "namespace":
        documents[0]["metadata"]["namespace"] = "other-tenant"
    elif change == "selector":
        resource(documents, "Service")["spec"]["selector"] = {"unrelated": "app"}
    elif change == "monitor":
        resource(documents, "ServiceMonitor")["spec"]["namespaceSelector"]["matchNames"] = ["*"]
    elif change == "tag":
        container["image"] = container["image"].split(":")[0] + ":main"
    elif change == "identity":
        rollout["template"]["metadata"]["labels"]["tenant"] = "other-tenant"
    elif change == "analysis":
        step = next(s["analysis"] for s in rollout["strategy"]["canary"]["steps"]
                    if "analysis" in s)
        step["templates"][0]["templateName"] = "missing"
    elif change == "demo_failure":
        env = next(
            item for item in container["env"] if item["name"] == "ENABLE_DEMO_FAILURE_ENDPOINT"
        )
        env["value"] = "true"
    with pytest.raises(ContractError):
        validate(tenant, documents)
