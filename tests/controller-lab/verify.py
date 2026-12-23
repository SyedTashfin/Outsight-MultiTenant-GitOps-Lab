"""Actual Argo CD, Argo Rollouts and Prometheus controller assertions.

This program is executable only inside the isolated hosted runner provisioned
by run.sh. It changes desired workload state by commits to the local Git server.
"""

import json
import os
import pathlib
import re
import subprocess
import threading
import time

import yaml

LAB = pathlib.Path(os.environ["LAB_DIR"])
EVIDENCE = pathlib.Path(os.environ["LAB_EVIDENCE"])
IMAGE = os.environ["LAB_IMAGE_REPO"]
URL = os.environ["LAB_GIT_URL"]
WORK = LAB / "work"
assert os.environ.get("GITHUB_ACTIONS") == "true"
assert os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
assert pathlib.Path(os.environ["KUBECONFIG"]) == LAB / "kubeconfig"
EXPECTED_CONTEXT = f"k3d-gitops-{os.environ['GITHUB_RUN_ID']}-{os.environ['GITHUB_RUN_ATTEMPT']}"
records = []
checks = []
completed = False


def cmd(*args, input_text=None, check=True, timeout=60):
    return subprocess.run(
        args, input=input_text, text=True, capture_output=True, check=check, timeout=timeout
    )


def k(*args, input_text=None, check=True, timeout=60):
    return cmd("kubectl", *args, input_text=input_text, check=check, timeout=timeout)


def get(ns, kind, name=None):
    args = ["-n", ns, "get", kind]
    if name:
        args.append(name)
    return json.loads(k(*args, "-o", "json").stdout)


def apply(resource):
    k("apply", "-f", "-", input_text=json.dumps(resource))


def assert_check(name, result, detail=None):
    checks.append({"check": name, "pass": bool(result), "detail": detail})
    flush()
    assert result, f"Failed check: {name}: {detail}"


def flush():
    (EVIDENCE / "controller-report.json").write_text(
        json.dumps(
            {
                "scope": "disposable-github-hosted-kubernetes-controller-lab",
                "candidateGateCommit": "fd39327a005d5bae7a9281791ca17848d8df70d3",
                "sourceCommit": os.environ.get("GITHUB_SHA"),
                "githubRun": os.environ["GITHUB_RUN_ID"],
                "phases": records,
                "checks": checks,
                "passed": completed and bool(checks) and all(c["pass"] for c in checks),
            },
            indent=2,
        )
        + "\n"
    )


def digest(version):
    return (LAB / f"{version}.digest").read_text()


def rev():
    return cmd("git", "-C", str(WORK), "rev-parse", "HEAD").stdout.strip()


def advance(version):
    path = WORK / "charts/demo-api/tenants/tenant-b-values.yaml"
    data = yaml.safe_load(path.read_text())
    data["image"]["digest"] = digest(version)
    path.write_text(yaml.safe_dump(data, sort_keys=False))
    cmd("git", "-C", str(WORK), "add", str(path))
    cmd("git", "-C", str(WORK), "commit", "-m", f"Release {version} to standard tenant")
    return push()


def push():
    # The only remote of this local source is the temporary bare repository.
    cmd("git", "-C", str(WORK), "push", str(LAB / "served/release.git"), "lab:lab")
    cmd("git", "-C", str(LAB / "served/release.git"), "update-server-info")
    k(
        "-n",
        "argocd",
        "annotate",
        "application",
        "demo-api-tenant-b",
        "argocd.argoproj.io/refresh=hard",
        "--overwrite",
    )
    return rev()


def wait_for(label, predicate, timeout=360):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            result = predicate()
            if result:
                print(f"{label}: observed", flush=True)
                return result
        except (subprocess.CalledProcessError, KeyError, json.JSONDecodeError):
            pass
        time.sleep(3)
    raise RuntimeError(f"Timed out: {label}")


def view(tenant):
    app = get("argocd", "application", f"demo-api-{tenant}")
    rollout = get(tenant, "rollout", "demo-api")
    runs = get(tenant, "analysisruns")["items"]
    pods = get(tenant, "pods")["items"]
    return app, rollout, runs, pods


def phase_snapshot(label, revision, version, required_status="Healthy"):
    def predicate():
        app, rollout, runs, pods = view("tenant-b")
        status = rollout.get("status", {})
        sync = app.get("status", {}).get("sync", {})
        image = rollout["spec"]["template"]["spec"]["containers"][0]["image"]
        if sync.get("revision") != revision or sync.get("status") != "Synced":
            return None
        if str(status.get("observedGeneration")) != str(rollout["metadata"]["generation"]):
            return None
        if required_status == "Degraded" and not status.get("abort"):
            return None
        if status.get("phase") != required_status or image != f"{IMAGE}@{digest(version)}":
            return None
        if required_status == "Healthy" and status.get("stableRS") != status.get("currentPodHash"):
            return None
        return app, rollout, runs, pods

    app, rollout, runs, pods = wait_for(label, predicate)
    stamp = time.time()
    data = {
        "label": label,
        "time": stamp,
        "gitRevision": revision,
        "requestedImage": rollout["spec"]["template"]["spec"]["containers"][0]["image"],
        "rolloutPhase": rollout["status"]["phase"],
        "observedGeneration": rollout["status"].get("observedGeneration"),
        "aborted": rollout["status"].get("abort", False),
        "stableHash": rollout["status"].get("stableRS"),
        "candidateHash": rollout["status"].get("currentPodHash"),
        "analysisRuns": [r["metadata"]["name"] for r in runs],
    }
    records.append(data)
    for name, value in (("app", app), ("rollout", rollout), ("analyses", runs), ("pods", pods)):
        (EVIDENCE / f"{label}-{name}.json").write_text(json.dumps(value, indent=2) + "\n")
    flush()
    assert_check(f"{label} exact Git revision and desired digest", True, data)
    return data, runs, pods


def assert_analysis(label, runs, candidate_hash, phase):
    matching = [
        r
        for r in runs
        if any(
            a.get("name") == "candidateRevision" and a.get("value") == candidate_hash
            for a in r["spec"].get("args", [])
        )
        and r.get("status", {}).get("phase") == phase
    ]
    assert_check(
        label,
        bool(matching),
        [
            {"name": r["metadata"]["name"], "metrics": r["status"].get("metricResults", [])}
            for r in matching
        ],
    )
    return matching


def actual_digest(pods, hash_value, expected):
    def predicate():
        target = [
            p
            for p in get("tenant-b", "pods")["items"]
            if p["metadata"].get("labels", {}).get("rollouts-pod-template-hash") == hash_value
            and not p["metadata"].get("deletionTimestamp")
            and p.get("status", {}).get("phase") == "Running"
        ]
        ids = [
            c.get("imageID", "")
            for p in target
            for c in p["status"].get("containerStatuses", [])
            if c.get("ready")
        ]
        if len(target) != 4 or len(ids) != 4 or not all(x.endswith(expected) for x in ids):
            return None
        endpoints = get("tenant-b", "endpoints", "demo-api-stable")
        ready_names = {
            a.get("targetRef", {}).get("name")
            for subset in endpoints.get("subsets", [])
            for a in subset.get("addresses", [])
        }
        if ready_names != {p["metadata"]["name"] for p in target}:
            return None
        return {"imageIDs": ids, "readyStableEndpoints": sorted(ready_names)}

    result = wait_for("all four running stable pods match Git digest and Service", predicate, 90)
    assert_check("All four stable endpoints running exact Git digest", True, result)


def probe_from(ns, pod, host, expected):
    code = """
import json, socket, sys, urllib.error, urllib.request
host = sys.argv[1]
result = {"resolved": socket.gethostbyname(host)}
try:
    with urllib.request.urlopen("http://" + host + ":8000/", timeout=3) as r:
        result.update(status=r.status, tenant=json.load(r)["tenant"], kind="http")
except urllib.error.HTTPError as e:
    result.update(status=e.code, kind="http")
except urllib.error.URLError as e:
    if isinstance(e.reason, (TimeoutError, ConnectionRefusedError)):
        result.update(kind="transport_denied", reason=type(e.reason).__name__)
    else:
        raise
except (TimeoutError, ConnectionRefusedError) as e:
    result.update(kind="transport_denied", reason=type(e).__name__)
print(json.dumps(result))
"""
    results = []
    for _ in range(1 if expected else 3):
        out = k("-n", ns, "exec", pod, "--", "python", "-c", code, host)
        results.append(json.loads(out.stdout))
    assert_check(
        f"{ns} -> {host} {'allowed' if expected else 'denied'}",
        all(
            x["kind"] == "http" and x.get("status") == 200 and x.get("tenant") == ns
            if expected
            else x["kind"] == "transport_denied"
            for x in results
        ),
        results,
    )


def probe_pod(ns, continuous):
    if continuous:
        script = pathlib.Path(__file__).with_name("probe.py").read_text()
        argv = ["python", "-u", "-c", script]
        name = "release-probe"
    else:
        argv = ["python", "-c", "import time; time.sleep(3600)"]
        name = "isolation-probe"
    apply(
        {
            "apiVersion": "v1",
            "kind": "Pod",
            "metadata": {"name": name, "namespace": ns, "labels": {"fixture-probe": "true"}},
            "spec": {
                "automountServiceAccountToken": False,
                "restartPolicy": "Never",
                "securityContext": {
                    "runAsNonRoot": True,
                    "runAsUser": 10001,
                    "seccompProfile": {"type": "RuntimeDefault"},
                },
                "containers": [
                    {
                        "name": "probe",
                        "image": f"{IMAGE}@{digest('baseline')}",
                        "command": argv,
                        "securityContext": {
                            "allowPrivilegeEscalation": False,
                            "readOnlyRootFilesystem": True,
                            "capabilities": {"drop": ["ALL"]},
                        },
                    }
                ],
            },
        }
    )
    k("-n", ns, "wait", "--for=condition=Ready", f"pod/{name}", "--timeout=120s", timeout=140)
    return name


def submit_apps():
    for ns in ("tenant-a", "tenant-b"):
        apply(
            {
                "apiVersion": "argoproj.io/v1alpha1",
                "kind": "AppProject",
                "metadata": {"name": f"isolated-release-{ns}", "namespace": "argocd"},
                "spec": {
                    "sourceRepos": [URL],
                    "destinations": [{"server": "https://kubernetes.default.svc", "namespace": ns}],
                    "clusterResourceWhitelist": [],
                    "namespaceResourceWhitelist": [
                        {"group": g, "kind": kind}
                        for g, kind in [
                            ("argoproj.io", "Rollout"),
                            ("argoproj.io", "AnalysisTemplate"),
                            ("", "Service"),
                            ("", "ServiceAccount"),
                            ("rbac.authorization.k8s.io", "Role"),
                            ("rbac.authorization.k8s.io", "RoleBinding"),
                            ("policy", "PodDisruptionBudget"),
                            ("networking.k8s.io", "NetworkPolicy"),
                            ("monitoring.coreos.com", "ServiceMonitor"),
                        ]
                    ],
                },
            }
        )
    for ns in ("tenant-a", "tenant-b"):
        apply(
            {
                "apiVersion": "v1",
                "kind": "Namespace",
                "metadata": {
                    "name": ns,
                    "labels": {"pod-security.kubernetes.io/enforce": "restricted"},
                },
            }
        )
        apply(
            {
                "apiVersion": "v1",
                "kind": "ResourceQuota",
                "metadata": {"name": "lab-budget", "namespace": ns},
                "spec": {
                    "hard": {"pods": "10", "services": "6", "configmaps": "10", "secrets": "10"}
                },
            }
        )
        apply(
            {
                "apiVersion": "argoproj.io/v1alpha1",
                "kind": "Application",
                "metadata": {"name": f"demo-api-{ns}", "namespace": "argocd"},
                "spec": {
                    "project": f"isolated-release-{ns}",
                    "source": {
                        "repoURL": URL,
                        "targetRevision": "lab",
                        "path": "charts/demo-api",
                        "helm": {"valueFiles": ["values-common.yaml", f"tenants/{ns}-values.yaml"]},
                    },
                    "destination": {"server": "https://kubernetes.default.svc", "namespace": ns},
                    "ignoreDifferences": [
                        {
                            "group": "",
                            "kind": "Service",
                            "jsonPointers": ["/spec/selector/rollouts-pod-template-hash"],
                        }
                    ],
                    "syncPolicy": {
                        "automated": {"prune": True, "selfHeal": True},
                        "syncOptions": ["RespectIgnoreDifferences=true"],
                    },
                },
            }
        )


def active_targets(label):
    """Prove that the actual operator generated the expected monitor targets."""
    path = (
        "/api/v1/namespaces/observability/services/"
        "http:kube-prometheus-stack-prometheus:http/proxy/api/v1/targets"
    )
    expected = {"serviceMonitor/tenant-a/demo-api/0", "serviceMonitor/tenant-b/demo-api/0"}

    def predicate():
        response = json.loads(k("get", "--raw", path).stdout)
        active = response["data"]["activeTargets"]
        # Always preserve the latest discovery response, even if a target is
        # absent/down or mislabeled. This is a real observation, not a pass.
        (EVIDENCE / f"{label}-prometheus-targets-last.json").write_text(
            json.dumps(
                [
                    {
                        "scrapePool": t.get("scrapePool"),
                        "labels": t.get("labels"),
                        "health": t.get("health"),
                        "lastError": t.get("lastError"),
                        "lastScrape": t.get("lastScrape"),
                    }
                    for t in active
                ],
                indent=2,
            )
        )
        if not active or {t["scrapePool"] for t in active} != expected:
            return None
        if not all(
            t.get("health") == "up"
            and t["labels"].get("rollout_revision")
            and t["labels"].get("rollout_release")
            and t["labels"].get("tenant")
            for t in active
        ):
            return None
        for ns in ("tenant-a", "tenant-b"):
            hash_value = get(ns, "rollout", "demo-api")["status"]["stableRS"]
            if not any(
                t["labels"].get("namespace") == ns
                and t["labels"].get("tenant") == ns
                and t["labels"].get("rollout_revision") == hash_value
                and t["labels"].get("rollout_release") == f"demo-api-{ns}"
                for t in active
            ):
                return None
        return active

    # The preceding run observed config reload 71 seconds after rollout
    # readiness, leaving only 20s of its 90s budget for discovery and scraping.
    # This bounded budget accommodates mounted Secret propagation + two scrapes.
    targets = wait_for(f"{label} monitor discovery and live revision labels", predicate, 240)
    (EVIDENCE / f"{label}-prometheus-targets.json").write_text(json.dumps(targets, indent=2))
    assert_check(
        f"{label} real ServiceMonitor targets carry live revision identity",
        True,
        [{"scrapePool": t["scrapePool"], "labels": t["labels"]} for t in targets],
    )


def sample_stable_endpoints(stop):
    """Observe routing/termination during the bad change; no cluster writes."""
    path = EVIDENCE / "bad-window-endpoints.jsonl"
    with path.open("w") as out:
        while not stop.is_set():
            record = {"time": time.time()}
            try:
                raw = k(
                    "-n",
                    "tenant-b",
                    "get",
                    "endpointslice",
                    "-l",
                    "kubernetes.io/service-name=demo-api-stable",
                    "-o",
                    "json",
                    timeout=5,
                )
                record["endpoints"] = [
                    {
                        "pod": ep.get("targetRef", {}).get("name"),
                        "conditions": ep.get("conditions", {}),
                    }
                    for item in json.loads(raw.stdout)["items"]
                    for ep in item["endpoints"]
                ]
            except (subprocess.SubprocessError, KeyError, json.JSONDecodeError) as e:
                record["observationError"] = type(e).__name__
            out.write(json.dumps(record) + "\n")
            out.flush()
            stop.wait(1)


def main():
    global completed
    assert k("config", "current-context").stdout.strip() == EXPECTED_CONTEXT
    submit_apps()
    base, _, pods = phase_snapshot("baseline", rev(), "baseline")
    actual_digest(pods, base["stableHash"], digest("baseline"))
    wait_for(
        "premium stable",
        lambda: get("tenant-a", "rollout", "demo-api").get("status", {}).get("phase") == "Healthy",
    )
    active_targets("baseline")
    pod_a = probe_pod("tenant-a", False)
    pod_b = probe_pod("tenant-b", True)
    probe_from("tenant-a", pod_a, "demo-api-stable", True)
    probe_from("tenant-b", pod_b, "demo-api-stable", True)
    # First resolve DNS; cross-tenant failure must not simply be DNS failure.
    for src, dst, pod in (("tenant-a", "tenant-b", pod_a), ("tenant-b", "tenant-a", pod_b)):
        host = f"demo-api-stable.{dst}.svc.cluster.local"
        resolved = k(
            "-n",
            src,
            "exec",
            pod,
            "--",
            "python",
            "-c",
            f"import socket; print(socket.gethostbyname('{host}'))",
        )
        assert_check(f"DNS resolves other tenant {dst}", bool(resolved.stdout.strip()))
        probe_from(src, pod, host, False)
        actor = f"system:serviceaccount:{src}:tenant-viewer"
        for namespace, resource, expected in (
            (src, "pods", True),
            (dst, "pods", False),
            (src, "secrets", False),
        ):
            test = k(
                "auth", "can-i", "get", resource, "-n", namespace, f"--as={actor}", check=False
            )
            assert_check(
                f"RBAC {src} -> {namespace} {resource}",
                test.stdout.strip() == ("yes" if expected else "no"),
            )
    healthy_rev = advance("healthy")
    good, good_runs, pods = phase_snapshot("healthy", healthy_rev, "healthy")
    assert_analysis(
        "Candidate-specific healthy AnalysisRun", good_runs, good["candidateHash"], "Successful"
    )
    actual_digest(pods, good["stableHash"], digest("healthy"))
    wait_for(
        "healthy version receives stable traffic",
        lambda: any(
            x.get("service") == "stable"
            and x.get("version") == "healthy"
            and x.get("status") == 200
            and time.time() - x.get("time", 0) < 3
            for line in k(
                "-n", "tenant-b", "logs", "release-probe", "--tail=20"
            ).stdout.splitlines()
            if line.startswith("{")
            for x in [json.loads(line)]
        ),
        timeout=30,
    )
    bad_start = time.time()
    stop_endpoints = threading.Event()
    sampler = threading.Thread(target=sample_stable_endpoints, args=(stop_endpoints,), daemon=True)
    sampler.start()
    try:
        bad_rev = advance("bad")
        bad, bad_runs, _ = phase_snapshot("bad-aborted", bad_rev, "bad", "Degraded")
    finally:
        stop_endpoints.set()
        sampler.join(timeout=6)
    failed = assert_analysis(
        "Candidate-specific bad AnalysisRun", bad_runs, bad["candidateHash"], "Failed"
    )
    assert_check("Bad release kept previous stable hash", bad["stableHash"] == good["stableHash"])
    # The policy uses 2 as its missing-evidence sentinel; prove that this
    # failed on genuine 5xx instead of merely a missing series.
    failing_values = []
    for r in failed:
        for m in r["status"].get("metricResults", []):
            if m.get("name") == "error-rate-5xx":
                for x in m.get("measurements", []):
                    if x.get("phase") == "Failed":
                        match = re.fullmatch(r"\[?([0-9]+(?:\.[0-9]+)?)\]?", x.get("value", ""))
                        if match:
                            failing_values.append(float(match.group(1)))
    assert_check(
        "Error gate observed actual unhealthy measurement, not sentinel",
        any(x > 2 for x in failing_values),
        failing_values,
    )
    # Capture continuous stable and candidate traffic before reverting desired state.
    # Require zero failed stable samples and no >3s gap in this observed interval.
    bad_end = time.time()
    (EVIDENCE / "bad-window.json").write_text(
        json.dumps(
            {
                "startEpoch": bad_start,
                "endEpoch": bad_end,
                "healthyHash": good["stableHash"],
                "badHash": bad["candidateHash"],
            },
            indent=2,
        )
    )
    raw = k("-n", "tenant-b", "logs", "release-probe").stdout
    (EVIDENCE / "bad-window-probes.jsonl").write_text(raw)
    lines = raw.splitlines()
    samples = [json.loads(line) for line in lines if line.strip()]
    assert all(x.get("service") in {"stable", "candidate"} for x in samples)
    samples.sort(key=lambda x: x["time"])
    stable = [x for x in samples if bad_start <= x["time"] <= bad_end and x["service"] == "stable"]
    candidate = [
        x for x in samples if bad_start <= x["time"] <= bad_end and x["service"] == "candidate"
    ]
    moments = [bad_start] + [x["time"] for x in stable] + [bad_end]
    gaps = [b - a for a, b in zip(moments, moments[1:])]
    assert_check(
        "Stable service did not fail during observed bad-release window",
        len(stable) >= 20
        and all(x.get("status") == 200 and x.get("version") == "healthy" for x in stable)
        and max(gaps, default=99) <= 3,
        {
            "samples": len(stable),
            "largestSampleGapSeconds": max(gaps, default=99),
            "durationSeconds": bad_end - bad_start,
            "startEpoch": bad_start,
            "endEpoch": bad_end,
            "nonHealthySamples": [
                x for x in stable if x.get("status") != 200 or x.get("version") != "healthy"
            ],
        },
    )
    assert_check(
        "Real candidate 503 responses observed", any(x.get("status") == 503 for x in candidate)
    )
    cmd("git", "-C", str(WORK), "revert", "--no-edit", bad_rev)
    revert = push()
    recovered, _, pods = phase_snapshot("git-reverted", revert, "healthy")
    assert_check(
        "Git revert restored previous stable revision",
        recovered["stableHash"] == good["stableHash"],
    )
    actual_digest(pods, recovered["stableHash"], digest("healthy"))
    a = get("tenant-a", "rollout", "demo-api")
    assert_check(
        "Premium tenant stayed on baseline digest",
        a["spec"]["template"]["spec"]["containers"][0]["image"].endswith(digest("baseline")),
    )
    probe_from("tenant-b", pod_b, "demo-api-stable", True)
    active_targets("git-reverted")
    completed = True
    flush()


if __name__ == "__main__":
    try:
        main()
    finally:
        flush()
