#!/bin/bash
set -eu
new=$1 old=$2 minutes=${3:-30}
kube() { kubectl -n carma "$@"; }

go_back() {
    kube scale deployment/api-new --replicas=0
    echo "rolled back: $old keeps serving"
    exit 1
}

kube set image deployment/api-new "api=carma:$new"
kube scale deployment/api-new --replicas=1
kube rollout status deployment/api-new --timeout=120s || go_back

deadline=$((SECONDS + minutes * 60))
while true; do
    sleep "${CHECK_EVERY:-20}"
    result=0
    kube exec deployment/api -- python -m assistant.watch --new "$new" --old "$old" --minutes "$minutes" || result=$?
    case $result in
        0) break ;;
        2) if [ $SECONDS -ge $deadline ]; then echo "not enough traffic to judge $new"; go_back; fi ;;
        *) go_back ;;
    esac
done

kube set image deployment/api "api=carma:$new"
kube rollout status deployment/api --timeout=180s || { kube rollout undo deployment/api; go_back; }
kube scale deployment/api-new --replicas=0
for page in web dealer; do
    kube set image "deployment/$page" "$page=carma:$new"
    kube rollout status "deployment/$page" --timeout=180s
done
echo "released: $new serves everyone"
