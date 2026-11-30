# Postgres on a single-node cluster: CloudNativePG, local disk and an NFS library

Immich was the first workload on this cluster with data that cannot be re-derived: a Postgres database of albums, people and favourites, beside a library of original photos. Everything before it was either stateless or a single SQLite file. This note covers where each kind of data lives, why Postgres is run by an operator, how the backup is proven, and what went wrong on the way. The manifests are in [`charts/immich`](../charts/immich) and [`charts/cloudnative-pg`](../charts/cloudnative-pg).

## The shape

```
 ArgoCD wave -1          ArgoCD wave 0
 CNPG operator   --->    Immich chart
 (CRDs)                    |
                           |-- Cluster CR "immich-postgres"  --> local-path PVC (node SSD)
                           |-- thumbnails, encoded video,    --> local-path PVCs
                           |   ML cache
                           |-- originals                     --> static NFS PV (NAS, RAIDZ1)
                           '-- CronJob 02:45: pg_dump -Fc    --> SSH to the NAS, then off-site
```

One node, one NAS. The cluster's only dynamic storage class is `local-path`.

## Decisions

**Storage follows the kind of data.** Three classes, three answers. The database goes on local disk: Postgres on a network share is the one layout the Immich documentation rules out, and a database that fsyncs through NFS inherits every hiccup of the link. Thumbnails, encoded video and the ML cache are derivable, and the timeline reads them constantly, so they are local too and are not backed up. The originals are large, written once and irreplaceable, so they live on the NAS pool, which has parity and its own copy policy.

**A static NFS volume over a provisioner or a host mount.** The library is one `PersistentVolume` with `nfs.server` and `nfs.path`, bound by name to one claim, reclaim policy `Retain`. A dynamic NFS provisioner would add a controller to manage exactly one directory. Mounting the share on the node and using `hostPath` is simpler still and fails open: if the mount is missing, the pod starts and writes photos to the node's root disk. With an NFS volume in the pod spec, a missing export means the pod does not start. For irreplaceable data, not starting is the correct failure.

**Ownership settled at the export.** The NAS maps every NFS client uid to one service account (`mapall`). The pods can run as whatever uid the chart picks and files always land with the same owner. This removes the usual uid-mismatch troubleshooting with photo apps on NFS, at the cost of the NAS trusting this one client address completely.

**An operator over a StatefulSet.** The Immich chart ships no database. The choice was a hand-written StatefulSet or CloudNativePG. The operator won on three points: bootstrap is declarative (`initdb` with the extensions created as superuser, so the app's migrations find them present), the app credentials are a Secret the operator creates and owns, and a second Postgres later is one short manifest. The cost is real: one more Application, and CRDs too large for a client-side apply, so the operator's Application needs `ServerSideApply=true`.

**Ordering by sync wave.** A `Cluster` resource cannot be applied before its CRD exists. The operator sits at wave -1 and its consumers at wave 0. Without it the first sync fails and succeeds on retry, which works and teaches you to ignore red.

**A nightly logical dump over the operator's native backups.** CloudNativePG can ship base backups and WAL to object storage, which gives point-in-time recovery. This cluster has no object store yet. The nightly job runs `pg_dump -Fc` from an init container on the same image as the database, so client and server versions cannot drift, lists the archive with `pg_restore` to prove it is readable, and streams it over SSH to a forced-command receiver on the NAS. The receiver verifies the tarball and only then writes a heartbeat metric; an alert fires when the heartbeat is older than 36 hours. The trade is explicit: up to 24 hours of metadata lost, no point-in-time recovery, and a dump that restores into any Postgres with no operator involved.

**Replicas belong to the operator on call.** A real restore starts by scaling the server to zero. ArgoCD self-heal would put it back within minutes, mid-restore. The Application ignores `/spec/replicas` on the server Deployment, so a manual scale sticks.

## Proving the backup

The restore was rehearsed the day the service went live: the newest dump restored into a scratch database on the live cluster, 71 tables, the same user count and admin account as the live one, in 14 seconds. The steps are a runbook in [`homelab-runbooks`](https://github.com/josephbannon-tech/homelab-runbooks/blob/main/restore/immich-database.md). A backup that has never been restored is a hypothesis.

## Lessons

- **Symptom:** the first pod ran, accepted an upload, and the NFS library stayed empty. **Root cause:** the chart mounts the library at `/data`; the image still defaulted to its legacy upload path, so files went to the container's writable layer. **Fix:** pin the media location to `/data` in the environment and mount nothing under the legacy path, because a populated one wins.
- **Symptom:** after that fix the server refused to start. **Root cause:** Immich checks for a marker file in each library folder so it never writes to an unmounted path, and a fresh volume has none. **Fix:** create the markers once by hand. The check is the same fail-closed idea as the static volume, one layer up.
- **Symptom:** ArgoCD showed the operator `Synced` and `Healthy` while it ran an older chart version than `Chart.yaml` declared. **Root cause:** a dependency tarball had been committed under the chart's `charts/` directory; Helm renders a vendored tarball in preference to the declared version, and nothing reports the difference. Four applications were affected for two days. **Fix:** untrack the tarballs, ignore them, and fail CI if one is ever tracked again. The check that found it was reading the `helm.sh/chart` label on running pods.
- **Symptom:** capacity alerts for the database volume tracked the node's disk, not the claim. **Root cause:** `local-path` volumes are directories on one filesystem, so kubelet reports the filesystem. **Fix:** none available at this layer. The per-claim alert is honest only for the NFS volume; the local ones are covered by the node disk alert.

## Limits

- One instance, no replica. The cluster is one node on purpose, so a standby would share every failure with its primary.
- A rebuild from Git recreates an empty database, and the app will migrate it and start. The dump has to go in before the server first runs. That ordering is a runbook step and is not enforced by anything.
- The originals have parity on the NAS and no off-site copy yet. That waits on object storage, which is also what would unlock the operator's native backups.
- The library is small so far. Nothing here has been tested at tens of thousands of assets.
