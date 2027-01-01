# Images built in this repo

Two small images the cluster runs that nobody else maintains for it. Each is one Dockerfile, built by [`.github/workflows/images.yaml`](../.github/workflows/images.yaml), gated on a Trivy scan, pushed to `ghcr.io/josephbannon-tech/homelab-gitops/<name>` and pinned by digest in the manifests.

| Image | Used by | Replaces |
|---|---|---|
| [`ssh-ship`](ssh-ship/Dockerfile) | the `ship` container of the five backup CronJobs (Radicale, Syncthing, Open WebUI, Immich database, Vaultwarden) | `instrumentisto/rsync-ssh` |
| [`tautulli-exporter`](tautulli-exporter/) | `charts/tautulli-exporter` | `nwalke/tautulli_exporter` |

## Why build them

Trivy Operator's first pass over the running cluster put both upstream images near the top of the list: 5 Critical and 18 High with a fix in one, 4 Critical and 26 High in the other. Neither had a newer tag to move to. One had not been pushed for eleven months, the other for four years, and that one was pinned at `:latest` because upstream never cut a tag.

A bump was not available, so the choice was accept or own. Both images do very little, which made owning them cheap:

- The backup jobs use a shell, busybox `tar`, `date` and an OpenSSH client. `ssh-ship` is Alpine plus `openssh-client` and nothing else. `rsync` was never called.
- The exporter makes one call to Tautulli's `get_activity` and prints seven gauges. `tautulli-exporter` is one Python file on the standard library, with the same metric names, so no dashboard or alert rule changed.

Chose this repo over a repo per image because the images exist only to serve manifests that live here, and a change to one is reviewed next to the manifest that pins it. `homelab-pim-tools` has its own repo because it is an application with its own release cycle.

## How they stay current

A digest pin stops an image changing under you. It also stops it being fixed. Three things keep these from going stale the way the upstream ones did:

1. **Renovate** bumps the `FROM` lines when Alpine or Python releases a new base.
2. **A weekly scheduled build** rebuilds on the current base with `apk upgrade`, so security fixes inside a base release reach the registry with no commit.
3. **Renovate** then proposes the new digest for the manifests as a PR, and the merge is the rollout.

The Trivy gate fails the build on any High or Critical that has a fix, on pull requests as well as on `main`. The runtime scan in the cluster is the second half: it catches what was clean at build time and is not any more.

## What the workflow proves before it pushes

- `ssh-ship`: run as the jobs run it (root, every capability dropped, read-only root filesystem), `ssh -V` starts and busybox `tar` still honours `--exclude` and gzip. The Syncthing job depends on `--exclude`.
- `tautulli-exporter`: unit tests against a local fake of the Tautulli API, then the built image run unprivileged and read-only with nothing to talk to. It must serve `/metrics`, report `tautulli_up 0` and stay up.

## Lesson

The upstream exporter was pinned by digest at `:latest` for six months and looked tidy in the manifest. The pin recorded which image ran. It said nothing about whether anyone still built it. Check the last push date before pinning a third-party image, and treat "no tags, only `:latest`" as the answer.
