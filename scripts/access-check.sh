#!/usr/bin/env bash
# Read-only access check for a deployed Thula project. Prints one PASS / FAIL / INFO line per check and exits
# non-zero if any check FAILs. It changes nothing: only GET requests, describe/list calls and IAM policy reads.
#
# Usage: scripts/access-check.sh <project_id> [region]
#   region defaults to `terraform -chdir=infra output -raw region`, else asia-south1.
# Needs: gcloud (logged in as an account that can read the project), curl, python3. terraform is optional.
#
# What "pass" means (see docs/security.md):
#   - anonymous requests to thula-web (/ and /api/health) are redirected to Google sign-in by Identity-Aware Proxy
#   - anonymous requests to thula-api are refused by Cloud Run IAM (403)
#   - no Cloud Run service grants allUsers / allAuthenticatedUsers
#   - Terraform-managed buckets enforce public access prevention
#   - no service account in the project has a user-managed key
#   - each Cloud Run service's run.invoker members are exactly the ones Terraform grants (docs/security.md layer 8)
#   - thula-pipeline accepts internal traffic only
#   - IAP is enabled on thula-web
#   - Identity Platform self sign-up is disabled
set -euo pipefail

if [ $# -lt 1 ] || [ -z "${1:-}" ]; then
  echo "usage: $0 <project_id> [region]" >&2
  exit 2
fi

PROJECT="$1"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
fails=0

pass() { printf 'PASS  %s\n' "$*"; }
fail() { printf 'FAIL  %s\n' "$*"; fails=$((fails + 1)); }
info() { printf 'INFO  %s\n' "$*"; }

tf_out() { # terraform output, empty when unavailable (no state access, no terraform, null output)
  if command -v terraform >/dev/null 2>&1; then
    terraform -chdir="${ROOT}/infra" output -raw "$1" 2>/dev/null || true
  fi
}

REGION="${2:-$(tf_out region)}"
REGION="${REGION:-asia-south1}"

service_url() { # Cloud Run service URL, empty when the service does not exist
  gcloud run services describe "$1" --project "${PROJECT}" --region "${REGION}" --format='value(status.url)' 2>/dev/null || true
}

WEB_URL="$(tf_out web_url)"
case "${WEB_URL}" in https://*) ;; *) WEB_URL="$(service_url thula-web)" ;; esac
API_URL="$(tf_out api_url)"
case "${API_URL}" in https://*) ;; *) API_URL="$(service_url thula-api)" ;; esac

TOKEN="$(gcloud auth print-access-token 2>/dev/null || true)"

echo "Thula access check: project ${PROJECT}, region ${REGION}"
echo "  web: ${WEB_URL:-<not found>}"
echo "  api: ${API_URL:-<not found>}"
echo

# --------------------------------------------------------------------------- anonymous HTTP
# Prints "<status> <redirect url>" for an anonymous GET (no cookies, no credentials, redirects not followed).
probe() {
  curl -s -o /dev/null --max-time 30 -w '%{http_code} %{redirect_url}' "$1" || true # 000 on network errors
}

expect_iap_redirect() { # $1 = label, $2 = url
  local out code loc
  out="$(probe "$2")"
  code="${out%% *}"
  loc="${out#* }"
  if [ "${code}" = "302" ] && [[ "${loc}" == https://accounts.google.com/* ]]; then
    pass "$1: anonymous GET -> 302 to accounts.google.com"
  else
    fail "$1: anonymous GET -> ${code} ${loc:-<no Location>} (expected 302 to accounts.google.com)"
  fi
}

if [ -n "${WEB_URL}" ]; then
  expect_iap_redirect "thula-web /" "${WEB_URL}/"
  expect_iap_redirect "thula-web /api/health" "${WEB_URL}/api/health"
else
  fail "thula-web: service not found in ${PROJECT}/${REGION}"
fi

if [ -n "${API_URL}" ]; then
  out="$(probe "${API_URL}/health")"
  code="${out%% *}"
  if [ "${code}" = "403" ]; then
    pass "thula-api /health: anonymous GET -> 403 (Cloud Run IAM)"
  else
    fail "thula-api /health: anonymous GET -> ${code} (expected 403)"
  fi
else
  fail "thula-api: service not found in ${PROJECT}/${REGION}"
fi

# --------------------------------------------------------------------------- Cloud Run IAM
services="$(gcloud run services list --project "${PROJECT}" --region "${REGION}" \
  --filter='metadata.name ~ ^thula-' --format='value(metadata.name)' 2>/dev/null || true)"
for required in thula-api thula-web; do
  if ! grep -qx "${required}" <<< "${services}"; then
    fail "${required}: not listed by gcloud run services list (cannot check its IAM policy)"
  fi
done
for svc in ${services}; do
  if ! policy="$(gcloud run services get-iam-policy "${svc}" --project "${PROJECT}" --region "${REGION}" \
    --format=json 2>/dev/null)"; then
    fail "${svc}: could not read the IAM policy"
    continue
  fi
  if grep -Eq '"(allUsers|allAuthenticatedUsers)"' <<< "${policy}"; then
    fail "${svc}: IAM policy grants allUsers or allAuthenticatedUsers"
  else
    pass "${svc}: no allUsers / allAuthenticatedUsers in the IAM policy"
  fi
done

# --------------------------------------------------------------------------- IAP on thula-web
iap="$(gcloud run services describe thula-web --project "${PROJECT}" --region "${REGION}" --format=json 2>/dev/null |
  python3 -c 'import json,sys
try: print(json.load(sys.stdin)["metadata"]["annotations"].get("run.googleapis.com/iap-enabled", ""))
except Exception: print("")' || true)"
if [ "${iap}" != "true" ] && [ -n "${TOKEN}" ]; then # fall back to the Cloud Run v2 API field
  iap="$(curl -s --max-time 30 -H "Authorization: Bearer ${TOKEN}" \
    "https://run.googleapis.com/v2/projects/${PROJECT}/locations/${REGION}/services/thula-web" |
    python3 -c 'import json,sys
try: print(str(json.load(sys.stdin).get("iapEnabled", False)).lower())
except Exception: print("unknown")' || true)"
fi
if [ "${iap}" = "true" ]; then
  pass "thula-web: Identity-Aware Proxy enabled"
else
  fail "thula-web: Identity-Aware Proxy not enabled (got '${iap:-<empty>}')"
fi

# --------------------------------------------------------------------------- buckets
managed_buckets=("${PROJECT}-circulars" "${PROJECT}-uploads" "${PROJECT}-tfstate")
pap() {
  gcloud storage buckets describe "gs://$1" --project "${PROJECT}" \
    --format='value(public_access_prevention)' 2>/dev/null || echo "unreadable"
}
for b in "${managed_buckets[@]}"; do
  v="$(pap "${b}")"
  if [ "$(tr '[:upper:]' '[:lower:]' <<< "${v}")" = "enforced" ]; then
    pass "gs://${b}: public access prevention enforced"
  else
    fail "gs://${b}: public access prevention '${v:-<empty>}' (expected enforced)"
  fi
done
# Buckets created outside Terraform (e.g. Cloud Build source buckets) are reported, not judged.
others="$(gcloud storage buckets list --project "${PROJECT}" --format='value(name)' 2>/dev/null || true)"
for b in ${others}; do
  b="${b#gs://}"
  b="${b%/}"
  case " ${managed_buckets[*]} " in *" ${b} "*) continue ;; esac
  info "gs://${b} (not managed by Terraform): public access prevention '$(pap "${b}")'"
done

# --------------------------------------------------------------------------- service account keys
sas="$(gcloud iam service-accounts list --project "${PROJECT}" --format='value(email)' 2>/dev/null || true)"
if ! grep -q '^thula-' <<< "${sas}"; then
  fail "service accounts: no thula-* service accounts found (cannot check keys)"
fi
for sa in ${sas}; do
  if ! keys="$(gcloud iam service-accounts keys list --iam-account "${sa}" --project "${PROJECT}" \
    --managed-by=user --format='value(name)' 2>/dev/null)"; then
    fail "${sa}: could not list keys"
  elif [ -n "${keys}" ]; then
    fail "${sa}: has user-managed keys: $(tr '\n' ' ' <<< "${keys}")"
  else
    pass "${sa}: no user-managed keys"
  fi
done

# --------------------------------------------------------------------------- service-to-service invokers
# Sorted run.invoker members of a Cloud Run service; "missing" when the service does not exist.
invokers() {
  gcloud run services get-iam-policy "$1" --project "${PROJECT}" --region "${REGION}" --format=json 2>/dev/null |
    python3 -c 'import json,sys
try: p=json.load(sys.stdin)
except Exception: print("missing"); sys.exit()
print(" ".join(sorted(m for b in p.get("bindings",[]) if b.get("role")=="roles/run.invoker" for m in b.get("members",[]))))' || echo missing
}
PN="$(gcloud projects describe "${PROJECT}" --format='value(projectNumber)' 2>/dev/null || true)"
sa() { printf 'serviceAccount:thula-%s@%s.iam.gserviceaccount.com' "$1" "${PROJECT}"; }
check_invokers() { # service, expected members (space separated, sorted)
  got="$(invokers "$1")"
  if [ "${got}" = "missing" ]; then
    info "$1: not deployed"
  elif [ "${got}" = "$2" ]; then
    pass "$1: run.invoker = ${2:-<none>}"
  else
    fail "$1: run.invoker = ${got:-<none>} (expected ${2:-<none>})"
  fi
}
check_invokers thula-api "$(sa agents) $(sa pipeline)"
check_invokers thula-web "serviceAccount:service-${PN}@gcp-sa-iap.iam.gserviceaccount.com"
check_invokers thula-guard "$(sa api) $(sa pipeline)"
check_invokers thula-pipeline "$(sa pipeline)"
ing="$(gcloud run services describe thula-pipeline --project "${PROJECT}" --region "${REGION}" \
  --format='value(spec.template.metadata.annotations."run.googleapis.com/ingress",metadata.annotations."run.googleapis.com/ingress")' 2>/dev/null | tr '\t' '\n' | grep -v '^$' | head -1 || true)"
if [ -z "${ing}" ]; then
  info "thula-pipeline: ingress not readable or not deployed"
elif [ "${ing}" = "internal" ]; then
  pass "thula-pipeline: ingress internal only"
else
  fail "thula-pipeline: ingress '${ing}' (expected internal)"
fi

# --------------------------------------------------------------------------- Identity Platform sign-up
if [ -z "${TOKEN}" ]; then
  fail "Identity Platform: no access token (gcloud auth login)"
else
  signup="$(curl -s --max-time 30 -H "Authorization: Bearer ${TOKEN}" -H "x-goog-user-project: ${PROJECT}" \
    "https://identitytoolkit.googleapis.com/admin/v2/projects/${PROJECT}/config" |
    python3 -c 'import json,sys
try: print(str(json.load(sys.stdin).get("client", {}).get("permissions", {}).get("disabledUserSignup", False)).lower())
except Exception: print("unreadable")' || true)"
  if [ "${signup}" = "true" ]; then
    pass "Identity Platform: self sign-up disabled (client.permissions.disabledUserSignup = true)"
  else
    fail "Identity Platform: disabledUserSignup is '${signup:-<empty>}' (expected true)"
  fi
fi

echo
if [ "${fails}" -gt 0 ]; then
  echo "${fails} check(s) FAILED"
  exit 1
fi
echo "All checks passed"
