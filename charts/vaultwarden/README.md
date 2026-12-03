# vaultwarden

Self-hosted password vault for one user: [Vaultwarden](https://github.com/dani-garcia/vaultwarden),
an open-source server that speaks the Bitwarden API, used with the official
Bitwarden apps and browser extensions. Plain YAML, same shape as
`charts/radicale/`.

## Design

| Decision | Why |
|---|---|
| SQLite on a 1Gi local-path PVC | One user. Postgres would add an operator dependency to the one service that must restore simply |
| TLS outside the cluster | The Bitwarden clients refuse plain HTTP. `tailscale serve` on the operations VM already holds a certificate for the tailnet name and forwards to this NodePort, so the cluster needs no ingress controller or cert-manager for one service |
| NodePort fenced by a NetworkPolicy | A NodePort is reachable from the whole LAN. The policy admits the HTTPS front's address and the blackbox exporter pod, nothing else. `externalTrafficPolicy: Local` stops kube-proxy rewriting the source address, which is what makes an `ipBlock` rule meaningful |
| HTTPS address in a SealedSecret | `DOMAIN` contains the tailnet name, which stays out of a public repo |
| Admin panel off | `ADMIN_TOKEN` is unset. Settings are environment variables in the manifest, reviewed in Git; the panel would be a second login to guard |
| Sign-up closed | `SIGNUPS_ALLOWED` was `true` for the first boot only, so the one account could be created |
| Invitations, Send, emergency access, push relay off | Single user, no outbound mail, and Send links would resolve on the tailnet only. Without the relay the phone syncs when opened; desktop and browser sync live over the websocket |
| Non-root, read-only root filesystem | The image defaults to root on port 80; with `ROCKET_PORT` above 1024 it needs neither |
| ArgoCD ignores `/spec/replicas` | A restore needs the app held at zero without self-heal putting it back |

## Backup

`backup-cronjob.yaml`, nightly 02:55. An init container takes a SQLite
online backup from a read-only mount and runs `PRAGMA integrity_check` on the
copy, then tars it with `attachments/` and the server's RSA keys. A second
container streams the archive over SSH to a forced command on the NAS, which
verifies it and writes the heartbeat that `BackupHeartbeatStale` watches. The
off-site job picks up the newest archive at 03:15.

The server stores every vault item encrypted under the user's master
password, so the archive is ciphertext plus clear metadata (account e-mail,
counts, timestamps). The master password is in no backup. It lives on paper,
out of the house, because a vault hosted on the estate cannot be the only
home of a secret needed to rebuild the estate.

## Verified before merge

In a scratch namespace with this image digest and these settings:

- starts as uid 1000 with a read-only root filesystem, `/alive` answers 200,
  `/admin` answers "The admin panel is disabled";
- with the Service and NetworkPolicy applied: the HTTPS front's host and the
  blackbox exporter (`probe_success 1`, module `http_2xx`) get 200; two other
  LAN hosts and a pod in another namespace time out; the readiness probe
  keeps passing;
- the NAS receiver key refuses a shell (`restrict`, forced command).

## Not done here

- The HTTPS front is unmonitored (same known gap as the phone chat front).
- The restore rehearsal: scale to zero, wipe the PVC, restore from the NAS
  archive, log in from a phone. It runs before any real password goes in.
