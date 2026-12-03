#!/usr/bin/env bash
# PreToolUse guard for homelab-gitops (public repo).
# Blocks Write/Edit/MultiEdit that would introduce a plaintext secret into a
# GitOps tree where Argo CD will sync it and git history makes it permanent.
# The repo standard is Sealed Secrets, so plaintext `kind: Secret`, PEM private
# keys, and common token shapes are refused. `kind: SealedSecret` is allowed.
#
# Contract: exit 0 = allow, exit 2 = block (stderr is shown to Claude).
set -euo pipefail

input=$(cat)

file=$(echo "$input" | jq -r '.tool_input.file_path // empty')

# Content being written: Write uses .content, Edit/MultiEdit add via new_string.
content=$(echo "$input" | jq -r '
  [ .tool_input.content // empty,
    .tool_input.new_string // empty,
    ((.tool_input.edits // []) | map(.new_string) | join("\n")) ] | join("\n")')

# Files whose names mark them as already-encrypted are expected to hold ciphertext.
case "$file" in
  *sealed*|*.sops.*|*.enc.*|*.age) exit 0 ;;
esac

# Drop lines that are obvious placeholders to cut false positives.
scan=$(echo "$content" | grep -viE 'CHANGE[_-]?ME|REDACTED|PLACEHOLDER|EXAMPLE|<YOUR|x{6,}|dummy|fake|sample' || true)

hit() { echo "BLOCKED by secrets-scan hook: $1" >&2; echo "File: $file" >&2; echo "Use a SealedSecret (kubeseal) or SOPS instead of committing plaintext into this public GitOps repo." >&2; exit 2; }

# Plaintext Kubernetes Secret (SealedSecret is fine; this matches bare `kind: Secret`).
# A Secret with no data or stringData carries no value: the service-account-token
# kind is filled in by the cluster, so that shape is allowed.
if echo "$scan" | grep -qE '^[[:space:]]*kind:[[:space:]]*Secret[[:space:]]*$' &&
   echo "$scan" | grep -qE '^[[:space:]]*(data|stringData):'; then
  hit "plaintext 'kind: Secret' manifest"
fi

# PEM private keys.
echo "$scan" | grep -qE -- '-----BEGIN [A-Z ]*PRIVATE KEY-----' && hit "PEM private key"

# Known credential token shapes.
echo "$scan" | grep -qE 'AKIA[0-9A-Z]{16}' && hit "AWS access key id"
echo "$scan" | grep -qE 'ghp_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{22,}' && hit "GitHub token"
echo "$scan" | grep -qE 'glpat-[A-Za-z0-9_-]{20}' && hit "GitLab token"
echo "$scan" | grep -qE 'xox[bpoas]-[A-Za-z0-9-]{10,}' && hit "Slack token"
echo "$scan" | grep -qE 'eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.' && hit "JWT"

# Credentials pasted inline into a command or an env assignment. A variable
# or command substitution after the marker is fine; a literal value is not.
echo "$scan" | grep -qE "sshpass[[:space:]]+-p[[:space:]]*['\"]?[^[:space:]\$'\"]" && hit "inline sshpass password"
echo "$scan" | grep -qE 'PVEAPIToken=[^[:space:]$]+![^[:space:]$]+=[0-9a-fA-F-]{36}' && hit "Proxmox API token"
echo "$scan" | grep -qE '(GH|GITHUB)_TOKEN=["'"'"']?[A-Za-z0-9_]{20,}' && hit "GitHub token assignment"

exit 0
