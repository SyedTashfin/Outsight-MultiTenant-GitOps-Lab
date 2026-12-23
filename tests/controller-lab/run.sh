#!/usr/bin/env bash
set -euo pipefail
python tests/controller-lab/test_probe.py
# No workstation or existing cluster is permitted. Every mutation is to a new
# GitHub-hosted-runner cluster, a loopback registry and an internal Git server.
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted ]]
[[ "${GITHUB_REF:-}" == refs/heads/review/controller-lifecycle ]]
candidate=fd39327a005d5bae7a9281791ca17848d8df70d3
lab="$RUNNER_TEMP/gitops-controller-lab"
evidence="$RUNNER_TEMP/gitops-lifecycle-evidence"
mkdir -p "$lab" "$evidence"
cluster="gitops-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
registry="registry-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
gitserver_pid=""
export KUBECONFIG="$lab/kubeconfig"
export LAB_DIR="$lab" LAB_EVIDENCE="$evidence"
cleanup() {
  local rc=$?
  trap - EXIT
  if [[ -f "$KUBECONFIG" ]] && [[ "$(kubectl config current-context 2>/dev/null || true)" == "k3d-$cluster" ]]; then
    # Capture actual failure modes BEFORE deleting the disposable environment.
    kubectl get pods,deployments,statefulsets,services -A -o json \
      > "$evidence/cluster-workloads.json" 2>/dev/null || true
    kubectl get events -A -o json > "$evidence/cluster-events.json" 2>/dev/null || true
    kubectl get --raw /api/v1/namespaces/observability/services/http:kube-prometheus-stack-prometheus:http/proxy/api/v1/targets \
      > "$evidence/prometheus-targets-final.json" 2>/dev/null || true
    for ns in argocd argo-rollouts observability default; do
      kubectl -n "$ns" describe pods > "$evidence/$ns-pods-describe.txt" 2>/dev/null || true
    done
    kubectl -n default logs deploy/prometheus-operator --tail=250 \
      > "$evidence/prometheus-operator.log" 2>/dev/null || true
    kubectl -n observability logs statefulset/prometheus-release --all-containers --tail=250 \
      > "$evidence/prometheus.log" 2>/dev/null || true
    kubectl -n argocd logs deploy/argocd-repo-server --tail=250 \
      > "$evidence/argocd-repo-server.log" 2>/dev/null || true
    kubectl -n argocd logs statefulset/argocd-application-controller --tail=250 \
      > "$evidence/argocd-controller.log" 2>/dev/null || true
    for ns in tenant-a tenant-b; do
      kubectl -n "$ns" get rollout,analysisrun,pod,rs,service,networkpolicy -o json > "$evidence/$ns-final.json" 2>/dev/null || true
      kubectl -n "$ns" get events -o json > "$evidence/$ns-events.json" 2>/dev/null || true
    done
    kubectl -n argocd get applications -o json > "$evidence/applications.json" 2>/dev/null || true
    kubectl -n tenant-b logs release-probe > "$evidence/probes.jsonl" 2>/dev/null || true
  fi
  if [[ -n "$gitserver_pid" ]]; then kill "$gitserver_pid" 2>/dev/null || true; fi
  k3d cluster delete "$cluster" >/dev/null 2>&1 || true
  k3d registry delete "$registry" >/dev/null 2>&1 || true
  printf '%s\n' "$rc" > "$evidence/exit-code.txt"
  exit "$rc"
}
trap cleanup EXIT
k3d registry create "$registry" --port 127.0.0.1:5000
k3d cluster create "$cluster" --image rancher/k3s:v1.31.6-k3s1 --servers 1 --agents 1 \
  --registry-use "k3d-$registry:5000" --kubeconfig-update-default=false \
  --kubeconfig-switch-context=false --no-lb \
  --k3s-arg '--disable=traefik@server:*' --k3s-arg '--disable=servicelb@server:*' --wait
k3d kubeconfig get "$cluster" > "$KUBECONFIG"
chmod 600 "$KUBECONFIG"
[[ "$(kubectl config current-context)" == "k3d-$cluster" ]]
kubectl wait --for=condition=Ready node --all --timeout=120s
# Build three real versioned fixture images using the application's checked-in
# FastAPI metrics path; the bad version deliberately returns 503 at / only.
mkdir "$lab/build"
cp -R app requirements.txt "$lab/build/"
cp tests/controller-lab/fixture-Dockerfile "$lab/build/Dockerfile"
python - "$lab/build/app/main.py" <<'PY'
from pathlib import Path
import sys
p=Path(sys.argv[1]);s=p.read_text()
old='    return {"message": f"hello from {APP_NAME}", "tenant": TENANT_NAME}'
assert s.count(old)==1
p.write_text(s.replace(old, '    if os.getenv("LAB_FAIL") == "1":\n        raise HTTPException(status_code=503, detail="synthetic release failure")\n    return {"message": APP_NAME, "tenant": TENANT_NAME, "version": os.getenv("LAB_VERSION"), "pod": os.getenv("POD_NAME")}'))
PY
export LAB_IMAGE_REPO="k3d-$registry:5000/demo-api"
for ver in baseline healthy bad; do
  fail=0; [[ "$ver" != bad ]] || fail=1
  image="localhost:5000/demo-api:$ver"
  docker build --build-arg LAB_VERSION="$ver" --build-arg LAB_FAIL="$fail" -t "$image" "$lab/build" > "$evidence/build-$ver.log" 2>&1
  docker push "$image" > "$evidence/push-$ver.log" 2>&1
  digest="$(docker inspect --format '{{index .RepoDigests 0}}' "$image" | cut -d@ -f2)"
  [[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]]
  printf '%s' "$digest" > "$lab/$ver.digest"
done
cp "$lab/"*.digest "$evidence/"
kubectl create namespace argocd
kubectl apply -n argocd -f https://raw.githubusercontent.com/argoproj/argo-cd/v2.14.11/manifests/install.yaml
kubectl create namespace argo-rollouts
kubectl apply -n argo-rollouts -f https://github.com/argoproj/argo-rollouts/releases/download/v1.8.3/install.yaml
# Verify controller startup separately so a failure has a precise phase.
kubectl -n argocd rollout status deployment/argocd-repo-server --timeout=300s
kubectl -n argocd rollout status statefulset/argocd-application-controller --timeout=300s
kubectl -n argo-rollouts rollout status deployment/argo-rollouts --timeout=300s
# Same operator and Prometheus versions as the previous pinned chart, without
# the unneeded stack. Still runs an actual ServiceMonitor-driven Prometheus.
for image in \
  quay.io/prometheus-operator/prometheus-operator:v0.80.1 \
  quay.io/prometheus-operator/prometheus-config-reloader:v0.80.1 \
  quay.io/prometheus/prometheus:v3.2.1; do
  timeout 150 docker pull "$image"
  k3d image import "$image" -c "$cluster"
done
curl -fsSL --retry 3 https://github.com/prometheus-operator/prometheus-operator/releases/download/v0.80.1/bundle.yaml -o "$lab/operator-bundle.yaml"
echo "740feb1f5efa5ff835bfa6e098397789e6f3435139c938aedf402aa2b25f6c8c  $lab/operator-bundle.yaml" | sha256sum -c
kubectl create -f "$lab/operator-bundle.yaml"
kubectl wait --for=condition=Established crd/servicemonitors.monitoring.coreos.com crd/prometheuses.monitoring.coreos.com --timeout=120s
kubectl -n default rollout status deployment/prometheus-operator --timeout=180s
kubectl apply -f tests/controller-lab/prometheus-fixture.yaml
for attempt in $(seq 1 40); do
  if kubectl -n observability get statefulset prometheus-release >/dev/null 2>&1; then break; fi
  sleep 3
done
kubectl -n observability rollout status statefulset/prometheus-release --timeout=180s
kubectl get --raw /api/v1/namespaces/observability/services/http:kube-prometheus-stack-prometheus:http/proxy/-/ready
# Exact tested candidate chart is copied to an isolated local fixture Git source.
mkdir "$lab/work" "$lab/served"
git archive "$candidate" charts/demo-api | tar -xf - -C "$lab/work"
python tests/controller-lab/prepare.py "$lab/work" "$LAB_IMAGE_REPO" "$(cat "$lab/baseline.digest")"
git -C "$lab/work" init -b lab
git -C "$lab/work" config user.name "Disposable release fixture"
git -C "$lab/work" config user.email "fixture@example.invalid"
git -C "$lab/work" add charts
git -C "$lab/work" commit -m "Baseline local fixture"
git clone --bare "$lab/work" "$lab/served/release.git"
git -C "$lab/served/release.git" update-server-info
# Smart Git HTTP is private to the disposable Docker bridge. The host runner
# already has git; no new container or remote repository is needed.
gitip="$(docker network inspect "k3d-$cluster" --format '{{ (index .IPAM.Config 0).Gateway }}')"
[[ "$gitip" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]
python tests/controller-lab/git_http.py --bind "$gitip" --port 8080 --root "$lab/served" \
  > "$evidence/git-http.log" 2>&1 &
gitserver_pid=$!
export LAB_GIT_URL="http://$gitip:8080/release.git"
for attempt in $(seq 1 20); do
  if git ls-remote "$LAB_GIT_URL" refs/heads/lab > "$evidence/git-ref.txt"; then break; fi
  sleep 1
done
grep -q "$(git -C "$lab/work" rev-parse HEAD)" "$evidence/git-ref.txt"
# Verify a real in-cluster client can reach the smart ref endpoint before
# involving Argo's repo-server; this detects routing and registry issues early.
kubectl run git-transport-probe --restart=Never --image="$LAB_IMAGE_REPO@$(cat "$lab/baseline.digest")" --command -- \
  python -c "import urllib.request; r=urllib.request.urlopen('$LAB_GIT_URL/info/refs?service=git-upload-pack',timeout=10); assert 'git-upload-pack-advertisement' in r.headers.get('Content-Type',''); print(r.status)"
for attempt in $(seq 1 30); do
  phase="$(kubectl get pod git-transport-probe -o jsonpath='{.status.phase}' 2>/dev/null || true)"
  [[ "$phase" != Succeeded ]] || break
  [[ "$phase" != Failed ]] || break
  sleep 3
done
kubectl logs git-transport-probe > "$evidence/git-transport-probe.log" 2>&1 || true
kubectl get pod git-transport-probe -o json > "$evidence/git-transport-probe.json"
[[ "$(kubectl get pod git-transport-probe -o jsonpath='{.status.phase}')" == Succeeded ]]
kubectl delete pod git-transport-probe --wait=false
python tests/controller-lab/verify.py
