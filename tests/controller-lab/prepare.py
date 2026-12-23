"""Generate an isolated fixture chart from the exact tested candidate branch."""

import pathlib
import sys

import yaml

root = pathlib.Path(sys.argv[1])
registry = sys.argv[2]
digest = sys.argv[3]
chart = root / "charts/demo-api"
rollout = chart / "templates/rollout.yaml"
s = rollout.read_text()
old = '          image: "{{ .Values.image.repository }}:{{ .Values.image.tag }}"'
assert s.count(old) == 1
s = s.replace(old, '          image: "{{ .Values.image.repository }}@{{ .Values.image.digest }}"')
s = s.replace(
    "    canary:\n",
    """    canary:
      stableService: {{ include "demo-api.fullname" . }}-stable
      canaryService: {{ include "demo-api.fullname" . }}-candidate
""",
    1,
)
s = s.replace(
    "    spec:\n      containers:",
    """    spec:
      automountServiceAccountToken: false
      terminationGracePeriodSeconds: 30
      securityContext:
        runAsNonRoot: true
        runAsUser: 10001
        seccompProfile:
          type: RuntimeDefault
      containers:""",
    1,
)
s = s.replace(
    "          env:\n",
    """          securityContext:
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
            capabilities:
              drop: ["ALL"]
          lifecycle:
            preStop:
              exec:
                command: ["python", "-c", "import time; time.sleep(10)"]
          env:
            - name: POD_NAME
              valueFrom:
                fieldRef:
                  fieldPath: metadata.name
""",
    1,
)
rollout.write_text(s)
# Separate service objects let us probe stable and candidate directly, with no
# traffic-weight claims. Avoid monitor selector labels to prevent double scrapes.
(chart / "templates/fixture-probe-services.yaml").write_text("""
{{- range $suffix := list "stable" "candidate" }}
---
apiVersion: v1
kind: Service
metadata:
  name: {{ include "demo-api.fullname" $ }}-{{ $suffix }}
spec:
  type: ClusterIP
  selector:
    {{- include "demo-api.selectorLabels" $ | nindent 4 }}
  ports:
    - name: http
      port: 8000
      targetPort: http
{{- end }}
""")
for tenant in ("tenant-a", "tenant-b"):
    p = chart / f"tenants/{tenant}-values.yaml"
    values = yaml.safe_load(p.read_text())
    values["image"] = {"repository": registry, "digest": digest}
    values["networkPolicy"] = {
        "enabled": True,
        "allowIngressFromObservability": True,
        "allowEgressToObservability": False,
    }
    if tenant == "tenant-b":
        # One replica at 20% may round the candidate down to zero. This lab
        # deliberately uses four replicas and a 25% checkpoint. It tests the
        # real gate, not precise production traffic weighting.
        values["replicaCount"] = 4
        values["rollout"]["steps"][0]["setWeight"] = 25
    values["rbac"] = {"argocd": {"enabled": False}}
    # No alert-manager rules are needed in this bounded release test.
    values["prometheusRule"] = {"enabled": False}
    p.write_text(yaml.safe_dump(values, sort_keys=False))
