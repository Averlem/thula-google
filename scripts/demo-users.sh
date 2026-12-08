#!/usr/bin/env bash
# Create or update demo sign-ins in Identity Platform with role claims (no Terraform resource for users).
# Reads DEMO_USERS from the environment: lines of  email|password|claims_json
# Usage: DEMO_USERS=... demo-users.sh <project>
set -euo pipefail
project="$1"
token="$(gcloud auth print-access-token)"
base="https://identitytoolkit.googleapis.com/v1/projects/${project}"
hdr=(-H "Authorization: Bearer ${token}" -H "X-Goog-User-Project: ${project}" -H "Content-Type: application/json")

json_escape() { python3 -c 'import json,sys; print(json.dumps(sys.stdin.read().rstrip("\n")))'; }

while IFS='|' read -r email password claims; do
  [ -z "$email" ] && continue
  lookup=$(curl -sS -X POST "${hdr[@]}" "${base}/accounts:lookup" -d "{\"email\":[\"${email}\"]}")
  uid=$(printf '%s' "$lookup" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d.get("users",[{}])[0].get("localId",""))')
  if [ -z "$uid" ]; then
    created=$(curl -sS -X POST "${hdr[@]}" "${base}/accounts" \
      -d "{\"email\":\"${email}\",\"password\":$(printf '%s' "$password" | json_escape),\"emailVerified\":true}")
    uid=$(printf '%s' "$created" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("localId",""))')
    [ -z "$uid" ] && { echo "create failed for ${email}: ${created}" >&2; exit 1; }
  fi
  attrs=$(printf '%s' "$claims" | json_escape)
  curl -sS -X POST "${hdr[@]}" "${base}/accounts:update" \
    -d "{\"localId\":\"${uid}\",\"password\":$(printf '%s' "$password" | json_escape),\"customAttributes\":${attrs}}" >/dev/null
  echo "ok ${email} (${uid})"
done <<< "${DEMO_USERS}"
