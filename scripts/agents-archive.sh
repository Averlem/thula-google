#!/usr/bin/env bash
# Deterministic .tar.gz of agents/ for Agent Engine inline source (data "external").
# Usage: agents-archive.sh <repo_root>   Prints {"b64":"...","sha":"..."}.
set -euo pipefail
root="$1"
tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
export COPYFILE_DISABLE=1  # no macOS AppleDouble files
if [ ! -d "$root/agents" ]; then printf '{"b64":"","sha":"missing"}\n'; exit 0; fi
( cd "$root/agents" && find . \( -name __pycache__ -o -name .venv -o -name .pytest_cache -o -name tests -o -name .DS_Store \) -prune \
    -o -type f -print | LC_ALL=C sort | tar --no-xattrs -cf - -T - ) | gzip -n -9 > "$tmp"
sha=$(shasum -a 256 "$tmp" | cut -c1-16)
{ printf '{"b64":"'; base64 < "$tmp" | tr -d '\n'; printf '","sha":"%s"}\n' "$sha"; }
