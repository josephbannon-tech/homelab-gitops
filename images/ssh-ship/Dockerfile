# syntax=docker/dockerfile:1
# ssh-ship: the "ship" container of every backup CronJob in this repo.
# Each job pipes a tar stream (busybox tar) to a forced command on the NAS
# over SSH. That needs a shell, tar, date and an OpenSSH client, nothing else.
#
# Replaces instrumentisto/rsync-ssh, which carried rsync (never used here) and
# had no release after 2026-01: the runtime scan counted 5 Critical and 18
# High with a fix and there was no newer tag to move to.
FROM alpine:3.25

# `apk upgrade` so a rebuild picks up Alpine security fixes between base
# image releases. The workflow rebuilds weekly for the same reason.
RUN apk upgrade --no-cache \
 && apk add --no-cache openssh-client-default \
 && ssh -V

# The jobs run as root with every capability dropped and a read-only root
# filesystem: the OpenSSH client refuses a uid with no passwd entry, and the
# mounted key is 0400 root. HOME is set to an emptyDir by the job.
ENTRYPOINT []
CMD ["/bin/sh"]
