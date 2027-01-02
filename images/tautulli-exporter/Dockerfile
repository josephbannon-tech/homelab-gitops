# syntax=docker/dockerfile:1
# tautulli-exporter: one standard-library Python file, no packages installed.
# Replaces nwalke/tautulli_exporter (last push 2022, 4 Critical and 26 High
# with a fix in the runtime scan, pinned at :latest because no tag existed).
FROM python:3.15-alpine3.25

# `apk upgrade` so a rebuild picks up Alpine security fixes between base
# image releases. pip and its vendored packages are not needed at runtime
# and are the usual source of findings in a Python base image.
RUN apk upgrade --no-cache \
 && python -m pip uninstall -y pip \
 && rm -rf /root/.cache

COPY exporter.py /app/exporter.py

# Unprivileged, nothing written at runtime: runs with a read-only root
# filesystem and every capability dropped.
USER 65534:65534
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
EXPOSE 9487
ENTRYPOINT ["python", "/app/exporter.py"]
