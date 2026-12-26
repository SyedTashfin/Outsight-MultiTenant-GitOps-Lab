"""Regression tests for workflow trust boundaries and local tenant contracts."""
import re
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
    assert set(data["jobs"]) == {"test", "dependency-audit"}
    job = data["jobs"]["test"]
    assert "permissions" not in job
    assert "if" not in job
    steps = job["steps"]
    runs = {step["run"] for step in steps if "run" in step}
    assert {"ruff check .", "pytest -q", "python scripts/validate_gitops.py"} <= runs
    actions = [step["uses"] for step in steps if "uses" in step]
    assert {action.split("@")[0] for action in actions} == {
        "actions/checkout", "actions/setup-python", "azure/setup-helm",
    }
    smoke = next(step["run"] for step in steps if step["name"].startswith("Build and smoke"))
    assert "docker build" in smoke and "docker run" in smoke
    assert "--read-only" in smoke and "--cap-drop ALL" in smoke
    assert "python scripts/smoke_container.py" in smoke and "docker push" not in smoke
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
    push = next(step for step in steps
                if step.get("uses", "").startswith("docker/build-push-action@"))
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


def test_all_third_party_actions_are_immutable_commit_pins():
    for path in (ROOT / ".github/workflows").glob("*.yml"):
        data = workflow(path.name)
        for job in data["jobs"].values():
            for step in job.get("steps", []):
                action = step.get("uses")
                if action:
                    assert re.fullmatch(r"[^@]+@[a-f0-9]{40}", action), (path, action)


def test_static_page_pr_is_read_only_and_cannot_deploy():
    data = workflow("release-review-pages.yml")
    assert "pull_request" in data["on"]
    assert data["permissions"] == {"contents": "read"}
    verify, deploy = data["jobs"]["verify"], data["jobs"]["deploy"]
    assert "pull_request" in verify["if"]
    assert "github.event_name != 'pull_request'" in deploy["if"]
    assert "github.ref == 'refs/heads/main'" in deploy["if"]
    assert deploy["permissions"] == {"pages": "write", "id-token": "write"}
    upload = next(step for step in verify["steps"]
                  if step.get("uses", "").startswith("actions/upload-pages-artifact@"))
    assert upload["if"] == deploy["if"]


def test_dependency_scan_is_explicit_advisory_and_read_only():
    data = workflow("ci.yml")["jobs"]["dependency-audit"]
    assert data["continue-on-error"] is True
    assert data["permissions"] == {"contents": "read"}
    commands = {step["run"] for step in data["steps"] if "run" in step}
    assert "python -m pip install pip-audit==2.10.1" in commands
    assert "pip-audit --strict -r requirements.txt" in commands
