#!/usr/bin/env bash
# Import circular PDFs from Cloud Storage into the Vertex AI Search data store (no Terraform resource for imports).
# Usage: search-import.sh <project> <location> <data_store_id> <gcs_glob>
set -euo pipefail
project="$1"; location="$2"; store="$3"; uri="$4"
host="discoveryengine.googleapis.com"
[ "$location" != "global" ] && host="${location}-discoveryengine.googleapis.com"
token="$(gcloud auth print-access-token)"
url="https://${host}/v1/projects/${project}/locations/${location}/collections/default_collection/dataStores/${store}/branches/default_branch/documents:import"
# Import errors go next to the PDFs (gs://<bucket>/search-import-errors/), so the service needs no bucket of its own.
bucket="${uri#gs://}"; bucket="${bucket%%/*}"
body=$(printf '{"gcsSource":{"inputUris":["%s"],"dataSchema":"content"},"reconciliationMode":"INCREMENTAL","errorConfig":{"gcsPrefix":"gs://%s/search-import-errors/"}}' "$uri" "$bucket")
resp=$(curl -sS -X POST "$url" -H "Authorization: Bearer ${token}" -H "X-Goog-User-Project: ${project}" \
  -H "Content-Type: application/json" -d "$body")
echo "$resp"
echo "$resp" | grep -q '"name"' || { echo "import request failed" >&2; exit 1; }
