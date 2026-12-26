# Studio release guide for Azure K3s

The local bundle checks a candidate. Production promotion remains a separate operator decision. Keep v10 and the current provider settings for the first rollout. Hosted sessions and OAuth state are in process memory. Keep one Studio replica, plan for reauthentication during restarts and avoid overlapping replicas during OAuth.

## Local evidence

Run the bundle's full test script. It validates tracked paths, common token patterns and lockfile hash metadata. It builds Studio with a unique local tag, no published ports and a network-disabled runtime. It checks a signed-out response twice across restart. Idle container stats cannot predict peak load. The database exercise dumps synthetic state into a second database in the disposable Postgres container and compares records. It does not back up Azure.

## Before promotion

1. Review every local commit since the deployed revision. Require the exact candidate SHA to pass GitHub Actions. Check dependencies against current advisories with npm audit in frontend and a reviewed Python dependency scanner against the locked export. Scan the final Linux image and review findings. File checks alone cannot establish vulnerability status.
2. Record the current image digest, Deployment revision, configuration and secret versions, ingress host and persistent volumes privately. Take a database backup and restore it into isolated storage. Verify access controls and several history records. Keep existing archives and the previous image. No schema change is required here.
3. Build for the Azure node architecture from the reviewed commit. Use the same immutable Studio digest in staging and production. The local Mac smoke image and history API artifact are unsuitable substitutes for a verified registry digest.
4. Use an isolated staging namespace with its own OAuth callback, dummy data and separate storage. Require HTTPS, non-root execution, dropped capabilities, no Docker socket, resource limits and restricted ingress. Check CPU, memory, restarts, eviction events and latency during a representative cold repository load and a cancelled run. Compare with the existing version on equivalent resources. Stop on any OOM, unexplained restart or budget breach.

## Read-only deployment check

Set the six shell variables to the actual target. Use a read-only Kubernetes context and an image reference including its digest. Run from the repository root after staging the candidate. The script performs a Deployment GET and one public HTTPS GET without redirects or credentials.

```bash
python3 scripts/check_k3s.py --context "$CONTEXT" --namespace "$NAMESPACE" \
  --deployment "$DEPLOYMENT" --container "$CONTAINER" --image "$IMAGE" --url "$ORIGIN"
```

A signed-out 401 with the expected body and cache policy checks the authentication boundary. It cannot prove backend readiness. A plain HTTP probe against the protected route will fail. Verify ingress routing and the running pod image ID separately. Sign in as the operator, inspect /studio-api/ready on the same origin, run a scripted demo, verify history and logout. Confirm a different account is denied. In staging exercise provider failure, unavailable database, cache loss and restart. Never paste cookies or cluster secrets into reports.

## Rollback drill

Rehearse in staging. Use the deployment manager that owns the workload to restore the captured good digest and matching configuration. For a directly managed Deployment, inspect rollout history and use rollout undo with the verified prior revision, explicit context and namespace. Wait for rollout status. Verify pod digest, login, demo and history again. Earlier builds may lack the new cache header. Investigate data mismatches before any database restore. Keep production frozen if the drill fails.
