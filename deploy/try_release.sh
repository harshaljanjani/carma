#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
export CHECK_EVERY=10

build() { docker build -q -t "carma:$1" --build-arg "RELEASE=$1" "${@:2}" . > /dev/null; }

build first
build second
docker build -q -t carma:broken - > /dev/null <<'END'
FROM carma:first
USER root
RUN sed -i 's/^def _heuristic_intent(.*/&\n    return IntentClassification(intent="chitchat")/' /app/assistant/agent.py
USER carma
ENV CARMA_RELEASE=broken
END

kind create cluster --name carma --wait 120s
trap 'kind delete cluster --name carma' EXIT
kind load docker-image --name carma carma:first carma:second carma:broken

kubectl apply -f deploy/k8s/base/namespace.yaml
kubectl -n carma create secret generic carma --from-literal=db-password="$(openssl rand -hex 16)" \
    --from-literal=token-secret="$(openssl rand -hex 32)" --from-literal=staff-key="$(openssl rand -hex 16)"
kubectl kustomize deploy/k8s/rules-only | sed 's/carma:dev/carma:first/' | kubectl apply -f -
kubectl -n carma rollout status statefulset/db --timeout=180s
for part in api web dealer; do kubectl -n carma rollout status "deployment/$part" --timeout=180s; done

kubectl -n carma create configmap customers --from-file=experiments/serving/customers.py
kubectl apply -f deploy/customers.yaml
echo "== a good version"
deploy/release.sh second first 5
echo "== a version that stopped understanding searches"
if verdict=$(deploy/release.sh broken second 5); then echo "$verdict"; echo "the broken version was released"; exit 1; fi
echo "$verdict"
grep -q "customers ask about different things" <<< "$verdict"
serving=$(kubectl -n carma get deployment api -o jsonpath='{.spec.template.spec.containers[0].image}')
[ "$serving" = carma:second ]
echo "== what customers saw"
kubectl -n carma wait --for=condition=complete job/customers --timeout=600s
seen=$(kubectl -n carma logs job/customers)
echo "$seen"
grep -q '"failed": 0' <<< "$seen"
echo "== no pod can reach the internet"
reach() {
    kubectl -n carma exec deployment/api -- python -c "import socket
try: socket.create_connection(('$1', $2), 5); print('reached')
except (TimeoutError, OSError): print('blocked')"
}
[ "$(reach db 5432)" = reached ]
[ "$(reach 1.1.1.1 443)" = blocked ]
echo "all release checks passed"
