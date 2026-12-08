#!/usr/bin/env bash
# Content hash of source paths, for Terraform image tags (data "external").
# Usage: src-hash.sh <repo_root> <path>...   Prints {"hash":"<16 hex>"}.
set -euo pipefail
root="$1"; shift
cd "$root"
existing=()
for p in "$@"; do [ -e "$p" ] && existing+=("$p"); done
if [ ${#existing[@]} -eq 0 ]; then printf '{"hash":"missing"}\n'; exit 0; fi
h=$(find "${existing[@]}" \( -name node_modules -o -name .next -o -name out -o -name .venv -o -name __pycache__ \
      -o -name .pytest_cache -o -name '*.egg-info' -o -name .terraform -o -name .DS_Store \) -prune -o -type f -print0 \
    | LC_ALL=C sort -z | xargs -0 shasum -a 256 | shasum -a 256 | cut -c1-16)
printf '{"hash":"%s"}\n' "$h"
