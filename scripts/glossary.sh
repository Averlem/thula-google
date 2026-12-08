#!/usr/bin/env bash
# (Re)create the Cloud Translation glossary from a CSV in Cloud Storage (glossaries are immutable).
# Usage: glossary.sh <project> <location> <glossary_id> <gcs_uri> <lang,lang,...>
set -euo pipefail
project="$1"; location="$2"; gid="$3"; uri="$4"; langs="$5"
token="$(gcloud auth print-access-token)"
base="https://translation.googleapis.com/v3/projects/${project}/locations/${location}/glossaries"
hdr=(-H "Authorization: Bearer ${token}" -H "X-Goog-User-Project: ${project}" -H "Content-Type: application/json")

code=$(curl -sS -o /dev/null -w '%{http_code}' "${hdr[@]}" "${base}/${gid}")
if [ "$code" = "200" ]; then
  curl -sS -X DELETE "${hdr[@]}" "${base}/${gid}" >/dev/null
  for _ in $(seq 1 30); do
    sleep 4
    [ "$(curl -sS -o /dev/null -w '%{http_code}' "${hdr[@]}" "${base}/${gid}")" = "404" ] && break
  done
fi
codes=$(printf '"%s",' ${langs//,/ }); codes="[${codes%,}]"
body=$(printf '{"name":"projects/%s/locations/%s/glossaries/%s","languageCodesSet":{"languageCodes":%s},"inputConfig":{"gcsSource":{"inputUri":"%s"}}}' \
  "$project" "$location" "$gid" "$codes" "$uri")
resp=$(curl -sS -X POST "${hdr[@]}" "$base" -d "$body")
echo "$resp"
echo "$resp" | grep -q '"name"' || { echo "glossary create failed" >&2; exit 1; }
