"""Unit tests for API authentication and access control (thula.api.deps, thula.api.ratelimit, per-route rules).

Offline: the Google token verifiers (google.oauth2.id_token) are replaced by fakes keyed by token string, so the
real _verify_bearer / principal / App Check / rate-limit code runs end to end through FastAPI's TestClient.
Complements test_integration.py, test_appcheck_ratelimit.py, test_core_api.py and test_assistant_sessions.py
(which fake _verify_bearer itself) with the rules and attacks they do not cover. See docs/security.md.
"""

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from google.oauth2 import id_token

from thula.api import deps, ratelimit
from thula.api.app import app
from thula import store as store_module
from thula.config import settings
from thula.service import data as data_svc
from thula.store import MemoryStore, get_store
from test_core_api import BOARD, TINY

HOST = "testserver"  # TestClient's Host header: the audience a service-account token must carry is https://HOST

KAVITHA = {"X-Demo-Role": "teacher", "X-Demo-Teacher": "kavitha", "X-Demo-User": "kavitha"}
SURESH = {"X-Demo-Role": "teacher", "X-Demo-Teacher": "suresh", "X-Demo-User": "suresh"}
PRINCIPAL_A = {"X-Demo-Role": "principal", "X-Demo-School": "A", "X-Demo-User": "head-a"}
PRINCIPAL_B = {"X-Demo-Role": "principal", "X-Demo-School": "B", "X-Demo-User": "head-b"}
MINISTRY = {"X-Demo-Role": "ministry", "X-Demo-User": "min-1"}
ADMIN = {"X-Demo-Role": "admin", "X-Demo-User": "root"}


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ----------------------------------------------------------------------------- fixtures


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("THULA_MODE", "local")
    monkeypatch.setenv("THULA_AI_MODE", "stub")
    for k in ("THULA_APPCHECK", "THULA_RATELIMIT", "THULA_RATELIMIT_AI", "THULA_RATELIMIT_SOLVE",
              "THULA_RATELIMIT_INTAKE", "THULA_UPLOADS_BUCKET", "THULA_GUARD_URL"):
        monkeypatch.delenv(k, raising=False)
    settings.cache_clear()
    ratelimit.reset()
    st = MemoryStore()
    monkeypatch.setattr(store_module, "_store", st)
    monkeypatch.setattr(data_svc, "_cache", {})
    data_svc.seed_demo(st, data=TINY)
    yield TestClient(app)
    settings.cache_clear()
    ratelimit.reset()


@pytest.fixture()
def tokens(monkeypatch):
    """Fake Google verifiers. Firebase tokens: valid only with the project as audience. OIDC tokens: carry an
    `aud` that must equal the audience the API asks for (as google.oauth2.id_token does)."""
    project = settings().project
    sa = lambda name, proj=project: f"{name}@{proj}.iam.gserviceaccount.com"  # noqa: E731
    firebase = {
        "fb-kavitha": {"user_id": "uid-k", "role": "teacher", "teacher_id": "kavitha"},
        "fb-board": {"user_id": "uid-b", "role": "board"},
        "fb-claims-service": {"user_id": "uid-s", "role": "service"},
        "fb-claims-root": {"user_id": "uid-r", "role": "root"},
        "fb-no-role": {"sub": "sub-only"},
    }
    oidc = {
        "sa-agents": {"email": sa("thula-agents"), "email_verified": True, "aud": f"https://{HOST}"},
        "sa-pipeline": {"email": sa("thula-pipeline"), "email_verified": True, "aud": f"https://{HOST}"},
        "sa-guard": {"email": sa("thula-guard"), "email_verified": True, "aud": f"https://{HOST}"},
        "sa-build": {"email": sa("thula-build"), "email_verified": True, "aud": f"https://{HOST}"},
        "sa-other-project": {"email": sa("thula-agents", "evil-project"), "email_verified": True,
                             "aud": f"https://{HOST}"},
        "sa-unverified": {"email": sa("thula-agents"), "email_verified": False, "aud": f"https://{HOST}"},
        "sa-other-audience": {"email": sa("thula-agents"), "email_verified": True,
                              "aud": "https://thula-guard-123.asia-south1.run.app"},
    }
    seen: dict[str, list] = {"firebase": [], "oidc": []}

    def verify_firebase(token, request, audience=None):
        seen["firebase"].append((token, audience))
        if token not in firebase or audience != project:
            raise ValueError("Could not verify token")
        return dict(firebase[token])

    def verify_oidc(token, request, audience=None):
        seen["oidc"].append((token, audience))
        c = oidc.get(token)
        if c is None or (audience is not None and c["aud"] != audience):
            raise ValueError("Token has wrong audience")
        return dict(c)

    monkeypatch.setattr(id_token, "verify_firebase_token", verify_firebase)
    monkeypatch.setattr(id_token, "verify_oauth2_token", verify_oidc)
    monkeypatch.setattr(deps, "_google_request", lambda: None)
    return seen


def _cloud(monkeypatch, **env):
    """Cloud mode with App Check and rate limits off unless given (restored by monkeypatch + client teardown)."""
    monkeypatch.setenv("THULA_MODE", "cloud")
    monkeypatch.setenv("THULA_APPCHECK", env.pop("appcheck", "off"))
    monkeypatch.setenv("THULA_RATELIMIT", env.pop("ratelimit", "off"))
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    settings.cache_clear()


def _approved_plan(client) -> str:
    pid = client.post("/plans", json={}, headers=BOARD).json()["plan_id"]
    assert client.post(f"/plans/{pid}/approve", json={"note": "ok"}, headers=BOARD).status_code == 200
    return pid


# ----------------------------------------------------------------------------- _verify_bearer: Firebase users


@pytest.mark.parametrize("token", ["fb-claims-service", "fb-claims-root"])
def test_firebase_role_claim_service_or_unknown_becomes_public(client, tokens, token):
    """A Firebase user whose role claim is 'service' or unknown is treated as public, never as a service."""
    p = deps._verify_bearer(token, HOST)
    assert p.role == "public"
    assert client.get("/audit", headers={"X-Firebase-Auth": f"Bearer {token}"}).status_code == 403
    assert client.get("/teachers/kavitha", headers={"X-Firebase-Auth": f"Bearer {token}"}).status_code == 403


def test_firebase_token_checked_against_project_and_uid_falls_back_to_sub(client, tokens):
    """Firebase tokens are verified with the project as audience; uid comes from user_id, else sub."""
    p = deps._verify_bearer("fb-no-role", HOST)
    assert (p.role, p.uid, p.teacher_id, p.school_id) == ("public", "sub-only", None, None)
    assert tokens["firebase"][-1] == ("fb-no-role", settings().project)


def test_firebase_token_without_bearer_prefix_in_x_firebase_auth(client, tokens):
    """X-Firebase-Auth may carry the raw ID token; it is verified like a Bearer token."""
    assert client.get("/teachers/kavitha", headers={"X-Firebase-Auth": "fb-kavitha"}).status_code == 200
    assert client.get("/teachers/suresh", headers={"X-Firebase-Auth": "fb-kavitha"}).status_code == 403


def test_garbage_token_is_401(client, tokens):
    """A token neither verifier accepts is refused with 401 on any authenticated route."""
    assert client.get("/teachers/kavitha", headers=_bearer("forged")).status_code == 401
    assert client.get("/teachers/kavitha", headers={"X-Firebase-Auth": "Bearer forged"}).status_code == 401


def test_assistant_verifies_the_forwarded_user_once(client, tokens):
    """The rate limiter and assistant share the Firebase identity verified for this request."""
    headers = _bearer("sa-pipeline") | {"X-Firebase-Auth": "Bearer fb-kavitha"}
    reply = client.post("/assistant/sahaya/query", json={"message": "minimum years"}, headers=headers)
    assert reply.status_code == 200
    session = get_store().get("assistant_sessions", reply.json()["session_id"])
    assert (session["role"], session["teacher_id"]) == ("teacher", "kavitha")
    assert tokens["firebase"] == [("fb-kavitha", settings().project)]
    assert tokens["oidc"] == []


# ----------------------------------------------------------------------------- _verify_bearer: service accounts


@pytest.mark.parametrize("token", ["sa-other-project", "sa-guard", "sa-build", "sa-unverified", "sa-other-audience"])
def test_service_token_not_from_allowed_account_or_audience_is_401(client, tokens, token):
    """OIDC tokens from another project, a non-allowlisted SA, an unverified email or another audience are refused."""
    r = client.get("/audit", headers=_bearer(token))
    assert r.status_code == 401
    with pytest.raises(HTTPException) as e:
        deps._verify_bearer(token, HOST)
    assert e.value.status_code == 401


def test_service_token_is_checked_against_this_hosts_url(client, tokens):
    """The audience the API demands is https://<Host>; an allowlisted SA token minted for it gets role service."""
    assert client.get("/audit", headers=_bearer("sa-pipeline")).status_code == 200
    assert ("sa-pipeline", f"https://{HOST}") in tokens["oidc"]
    p = deps._verify_bearer("sa-pipeline", HOST)
    assert p.role == "service" and p.uid.startswith("thula-pipeline@")


def test_invalid_bearer_never_falls_back_to_demo_headers(client, tokens):
    """In local mode a bad token plus X-Demo-Role board is 401, not a board session."""
    r = client.get("/audit", headers=_bearer("forged") | {"X-Demo-Role": "board"})
    assert r.status_code == 401


def test_valid_token_beats_demo_headers_locally(client, tokens):
    """When a token is present the X-Demo-* headers are ignored, even in local mode."""
    h = {"X-Firebase-Auth": "Bearer fb-kavitha", "X-Demo-Role": "board", "X-Demo-Teacher": "suresh"}
    assert client.get("/audit", headers=h).status_code == 403
    assert client.get("/teachers/suresh", headers=h).status_code == 403


# ----------------------------------------------------------------------------- demo headers and cloud mode


@pytest.mark.parametrize("path", ["/audit", "/teachers/kavitha", "/rulebooks", "/staffing-confirmations"])
def test_cloud_mode_ignores_demo_headers(client, monkeypatch, path):
    """With THULA_MODE=cloud, X-Demo-Role admin/board/teacher headers give no rights (caller stays public)."""
    _cloud(monkeypatch)
    for h in (ADMIN, BOARD, KAVITHA):
        assert client.get(path, headers=h).status_code == 403, (path, h)


def test_cloud_mode_unknown_demo_role_is_public_not_400(client, monkeypatch):
    """In cloud mode an invalid X-Demo-Role is ignored (public), whereas locally it is a 400."""
    assert client.get("/audit", headers={"X-Demo-Role": "superuser"}).status_code == 400
    _cloud(monkeypatch)
    assert client.get("/audit", headers={"X-Demo-Role": "superuser"}).status_code == 403


def test_cloud_mode_non_bearer_authorization_is_public(client, tokens, monkeypatch):
    """A non-Bearer Authorization scheme is not verified and leaves the caller public (403, not 401)."""
    _cloud(monkeypatch)
    assert client.get("/audit", headers={"Authorization": "Basic Ym9hcmQ6eA=="}).status_code == 403
    assert tokens["firebase"] == [] and tokens["oidc"] == []


def test_cloud_mode_real_tokens_still_work(client, tokens, monkeypatch):
    """Cloud mode honours verified Firebase and service tokens while ignoring demo headers."""
    _cloud(monkeypatch)
    assert client.get("/audit", headers={"X-Firebase-Auth": "Bearer fb-board"}).status_code == 200
    assert client.get("/teachers/kavitha", headers={"X-Firebase-Auth": "Bearer fb-kavitha"}).status_code == 200
    assert client.get("/audit", headers=_bearer("sa-pipeline")).status_code == 200


# ----------------------------------------------------------------------------- acting-as (X-Thula-Role)


def test_user_token_cannot_act_as_another_role(client, tokens):
    """X-Thula-* headers from a Firebase user are ignored: a teacher cannot become board or another teacher."""
    h = {"X-Firebase-Auth": "Bearer fb-kavitha", "X-Thula-Role": "board", "X-Thula-Teacher": "suresh"}
    assert client.get("/audit", headers=h).status_code == 403
    assert client.get("/teachers/suresh", headers=h).status_code == 403
    assert client.get("/teachers/kavitha", headers=h).status_code == 200


def test_pipeline_cannot_downgrade_or_escalate_via_x_thula_role(client, tokens):
    """Only the agents SA may act-as: the pipeline SA's X-Thula-Role 'admin' is ignored, not a 400 and not admin."""
    h = _bearer("sa-pipeline") | {"X-Thula-Role": "admin"}
    assert client.get("/audit", headers=h).status_code == 200  # still plain service


@pytest.mark.parametrize("role", ["service", "admin", "Admin", "root", "recruit"])
def test_agents_cannot_act_as_service_admin_or_unknown_role(client, tokens, role):
    """The agents SA naming service, admin or a role outside ROLES is refused with 400."""
    r = client.get("/teachers/kavitha", headers=_bearer("sa-agents") | {"X-Thula-Role": role})
    assert r.status_code == 400


def test_agents_acting_as_principal_limited_to_that_school(client, tokens):
    """The agents SA acting as principal of A reads A's teachers only and cannot see the audit log."""
    h = _bearer("sa-agents") | {"X-Thula-Role": "principal", "X-Thula-School": "A"}
    assert client.get("/teachers/kavitha", headers=h).status_code == 200
    assert client.get("/teachers/suresh", headers=h).status_code == 403
    assert client.get("/audit", headers=h).status_code == 403
    assert {r["teacher_id"] for r in client.get("/requests?school_id=B", headers=h).json()} == {"kavitha", "nimal"}


def test_agents_acting_as_public_or_teacher_without_id_has_no_rights(client, tokens):
    """Acting as public (or as a teacher with no teacher id) gives no personal-record access."""
    pub = _bearer("sa-agents") | {"X-Thula-Role": "public"}
    assert client.get("/teachers/kavitha", headers=pub).status_code == 403
    assert client.post("/assistant/sahaya/query", json={"message": "hi"}, headers=pub).status_code == 401
    anon_teacher = _bearer("sa-agents") | {"X-Thula-Role": "teacher"}
    assert client.get("/teachers/kavitha", headers=anon_teacher).status_code == 403


def test_agents_without_x_thula_role_is_full_service(client, tokens):
    """With no X-Thula-Role the agents SA keeps role service, which passes every require() (documented limit)."""
    assert client.get("/audit", headers=_bearer("sa-agents")).status_code == 200
    assert client.get("/staffing-confirmations", headers=_bearer("sa-agents")).status_code == 200


# ----------------------------------------------------------------------------- App Check


def test_app_check_enforce_rejects_before_role_checks(client, tokens, monkeypatch):
    """In enforce mode any Firebase user (even role public) without App Check is 401; monitor lets it reach the 403."""
    h = {"X-Firebase-Auth": "Bearer fb-claims-root"}
    monkeypatch.setenv("THULA_APPCHECK", "enforce")
    settings.cache_clear()
    assert client.get("/teachers/kavitha", headers=h).status_code == 401
    monkeypatch.setattr(deps, "_verify_app_check", lambda t: {"app_id": "x"})
    monkeypatch.setenv("THULA_APPCHECK", "monitor")
    settings.cache_clear()
    assert client.get("/teachers/kavitha", headers=h).status_code == 403


def test_app_check_verifier_crash_is_401_in_enforce_and_allowed_in_monitor(monkeypatch):
    """A non-ValueError from the verifier (e.g. key fetch failure) refuses in enforce and only logs in monitor."""
    def boom(token):
        raise RuntimeError("jwks fetch failed")

    monkeypatch.setattr(deps, "_verify_app_check", boom)
    p = deps.Principal("teacher", "uid-k", "kavitha")
    monkeypatch.setattr(deps, "appcheck_mode", lambda: "enforce")
    with pytest.raises(HTTPException) as e:
        deps._check_app_check("tok", p)
    assert e.value.status_code == 401
    monkeypatch.setattr(deps, "appcheck_mode", lambda: "monitor")
    assert deps._check_app_check("tok", p) is None


def test_agents_acting_as_teacher_is_exempt_from_app_check(client, tokens, monkeypatch):
    """App Check applies only to Firebase users: the agents SA acting for a teacher passes in enforce mode."""
    monkeypatch.setenv("THULA_APPCHECK", "enforce")
    settings.cache_clear()
    h = _bearer("sa-agents") | {"X-Thula-Role": "teacher", "X-Thula-Teacher": "kavitha"}
    assert client.get("/teachers/kavitha", headers=h).status_code == 200
    assert client.get("/teachers/kavitha", headers={"X-Firebase-Auth": "Bearer fb-kavitha"}).status_code == 401


# ----------------------------------------------------------------------------- require()


@pytest.mark.parametrize("role,ok", [("board", True), ("admin", True), ("service", True), ("ministry", False),
                                     ("principal", False), ("teacher", False), ("public", False)])
def test_require_admits_listed_roles_plus_admin_and_service(role, ok):
    """require('board') admits board, admin and service, and answers 403 for every other role."""
    dep = deps.require("board")
    p = deps.Principal(role, "u")
    if ok:
        assert dep(p) is p
    else:
        with pytest.raises(HTTPException) as e:
            dep(p)
        assert e.value.status_code == 403


# ----------------------------------------------------------------------------- rate limits


def test_rate_limit_on_by_default_in_cloud_and_explicit_off_wins(monkeypatch):
    """THULA_RATELIMIT unset: off locally, on in cloud; an explicit 'off' disables it in cloud too."""
    monkeypatch.delenv("THULA_RATELIMIT", raising=False)
    monkeypatch.setenv("THULA_MODE", "local")
    settings.cache_clear()
    assert ratelimit.enabled() is False
    monkeypatch.setenv("THULA_MODE", "cloud")
    settings.cache_clear()
    assert ratelimit.enabled() is True
    monkeypatch.setenv("THULA_RATELIMIT", "off")
    assert ratelimit.enabled() is False
    settings.cache_clear()


def test_bad_limit_spec_falls_back_to_default(monkeypatch):
    """A malformed THULA_RATELIMIT_<GROUP> uses the group default rather than disabling the limit."""
    monkeypatch.setenv("THULA_RATELIMIT_SOLVE", "lots")
    assert ratelimit.limit_for("solve") == ratelimit.parse_limit(ratelimit.DEFAULTS["solve"])
    monkeypatch.setenv("THULA_RATELIMIT_SOLVE", "-5/60")
    assert ratelimit.limit_for("solve") == ratelimit.parse_limit(ratelimit.DEFAULTS["solve"])
    with pytest.raises(ValueError):
        ratelimit.rate_limit("unknown-group")


def test_anonymous_callers_share_one_bucket_despite_forwarded_for(client, monkeypatch):
    """Anonymous calls share one bucket: a fresh X-Forwarded-For per request does not dodge the limit."""
    monkeypatch.setenv("THULA_RATELIMIT", "on")
    monkeypatch.setenv("THULA_RATELIMIT_AI", "2/60")
    codes = [client.post("/assistant/sahaya/query", json={"message": "hi"},
                         headers={"X-Forwarded-For": f"10.0.0.{i}"}).status_code for i in range(3)]
    assert codes == [401, 401, 429]


def test_rate_limit_retry_after_is_at_least_one_second(client, monkeypatch):
    """Retry-After is a whole number of seconds and never 0, even when the bucket refills in under a second."""
    monkeypatch.setenv("THULA_RATELIMIT", "on")
    monkeypatch.setenv("THULA_RATELIMIT_AI", "1/0.5")
    body = {"message": "hi"}
    assert client.post("/assistant/nope/query", json=body, headers=KAVITHA).status_code == 404
    r = client.post("/assistant/nope/query", json=body, headers=KAVITHA)
    assert r.status_code == 429 and r.headers["Retry-After"] == "1"


def test_agents_acting_for_users_are_limited_per_user(client, tokens, monkeypatch):
    """The agents SA is exempt as itself, but acting for a user it is limited, with one bucket per acted-for user."""
    monkeypatch.setenv("THULA_RATELIMIT", "on")
    monkeypatch.setenv("THULA_RATELIMIT_AI", "1/60")
    body = {"message": "hi"}
    kav = _bearer("sa-agents") | {"X-Thula-Role": "teacher", "X-Thula-Teacher": "kavitha"}
    sur = _bearer("sa-agents") | {"X-Thula-Role": "teacher", "X-Thula-Teacher": "suresh"}
    assert client.post("/assistant/nope/query", json=body, headers=kav).status_code == 404
    assert client.post("/assistant/nope/query", json=body, headers=kav).status_code == 429
    assert client.post("/assistant/nope/query", json=body, headers=sur).status_code == 404
    for _ in range(3):  # as itself: exempt
        assert client.post("/assistant/nope/query", json=body, headers=_bearer("sa-agents")).status_code == 404


def test_rejected_credentials_spend_no_tokens(client, tokens, monkeypatch):
    """Rejected credentials leave the anonymous caller's first token available on a known assistant."""
    monkeypatch.setenv("THULA_RATELIMIT", "on")
    monkeypatch.setenv("THULA_RATELIMIT_AI", "1/60")
    path = "/assistant/sahaya/query"
    body = {"message": "hi"}
    for _ in range(3):
        assert client.post(path, json=body, headers=_bearer("forged")).status_code == 401
    assert client.post(path, json=body).status_code == 401
    assert client.post(path, json=body).status_code == 429


# ----------------------------------------------------------------------------- teachers and requests


def test_principal_reads_only_own_school_teachers(client):
    """A principal reads their own school's teacher records and gets 403 for another school's."""
    assert client.get("/teachers/kavitha", headers=PRINCIPAL_A).status_code == 200
    assert client.get("/teachers/nimal", headers=PRINCIPAL_A).status_code == 200
    assert client.get("/teachers/suresh", headers=PRINCIPAL_A).status_code == 403
    assert client.get("/teachers/kavitha", headers={"X-Demo-Role": "principal"}).status_code == 403  # no school


def test_principal_request_list_is_pinned_to_own_school(client):
    """GET /requests?school_id=B from principal A still returns only school A's requests."""
    rows = client.get("/requests?school_id=B", headers=PRINCIPAL_A).json()
    assert {r["teacher_id"] for r in rows} == {"kavitha", "nimal"}
    assert client.get("/requests", headers=KAVITHA).status_code == 403
    assert client.get("/requests", headers=MINISTRY).status_code == 403


def test_request_filing_and_confirmation_scoped(client):
    """Teachers file only for themselves; principals file and confirm only for their own school."""
    body = {"teacher_id": "suresh", "preferred_schools": ["A"], "reason": "other"}
    assert client.post("/requests", json=body, headers=KAVITHA).status_code == 403
    assert client.post("/requests", json=body, headers=PRINCIPAL_A).status_code == 403
    assert client.post("/requests", json=body, headers=MINISTRY).status_code == 403
    assert client.post("/requests", json=body, headers=PRINCIPAL_B).status_code == 200
    assert client.post("/requests/suresh/confirm", json={}, headers=PRINCIPAL_A).status_code == 403
    assert client.post("/requests/suresh/confirm", json={}, headers=KAVITHA).status_code == 403
    assert client.post("/requests/suresh/confirm", json={}, headers=PRINCIPAL_B).status_code == 200


def _draft_id(client) -> str:
    job = client.post("/intake/text", json={"teacher_id": "kavitha", "language": "en",
                                            "text": "I request a transfer to School B because my spouse works there."},
                      headers=KAVITHA).json()
    assert job["status"] == "awaiting_teacher_confirmation"
    return job["request_id"]


def test_principal_confirming_an_intake_draft_id_is_not_a_server_error(client):
    """A principal confirming an intake draft's id gets a 4xx, not an unhandled 500."""
    rid = _draft_id(client)
    c = TestClient(app, raise_server_exceptions=False)
    assert c.post(f"/requests/{rid}/confirm", json={}, headers=PRINCIPAL_A).status_code in (403, 404)


def test_board_cannot_confirm_an_unconfirmed_intake_draft(client):
    """An intake draft awaits the teacher's own confirmation; confirming it via /requests is refused."""
    rid = _draft_id(client)
    r = client.post(f"/requests/{rid}/confirm", json={}, headers=BOARD)
    assert r.status_code == 404
    assert data_svc.load_instance(get_store()).teacher_by_id["kavitha"].request.preferred_schools == ("B",)


# ----------------------------------------------------------------------------- plans


def test_draft_plans_hidden_from_teacher_and_principal(client):
    """Draft plans are not listed, readable, or chain-browsable for teachers and principals; ministry sees them."""
    pid = client.post("/plans", json={}, headers=BOARD).json()["plan_id"]
    for h in (KAVITHA, PRINCIPAL_A):
        assert client.get("/plans", headers=h).json() == []
        assert client.get(f"/plans/{pid}", headers=h).status_code == 403
        assert client.get(f"/plans/{pid}/items", headers=h).status_code == 403
        assert client.get(f"/plans/{pid}/chains", headers=h).status_code == 403
    assert client.get(f"/plans/{pid}", headers=MINISTRY).status_code == 200
    assert client.get("/plans").status_code == 403


def test_principal_plan_items_pinned_to_own_school(client):
    """On an approved plan, principal A's ?school_id=B is overridden: only rows touching school A come back."""
    pid = _approved_plan(client)
    rows = client.get(f"/plans/{pid}/items?school_id=B", headers=PRINCIPAL_A).json()
    assert rows and all("A" in (r.get("from_school"), r.get("to_school")) for r in rows)
    assert "suresh" not in {r["person_id"] for r in rows}  # B -> C only


def test_why_not_scoped_on_approved_plan(client):
    """Even on an approved plan, a teacher asks only about themselves and a principal only about their school."""
    pid = _approved_plan(client)
    assert client.get(f"/plans/{pid}/why-not/suresh", headers=KAVITHA).status_code == 403
    assert client.get(f"/plans/{pid}/why-not/kavitha", headers=KAVITHA).status_code == 200
    assert client.get(f"/plans/{pid}/why-not/nimal", headers=PRINCIPAL_A).status_code == 200
    assert client.get(f"/plans/{pid}/why-not/suresh", headers=PRINCIPAL_A).status_code == 403
    assert client.get(f"/plans/{pid}/why-not/kavitha", headers=MINISTRY).status_code == 403


def test_board_only_plan_actions(client):
    """Approve, override and appeal simulation are board-only; ministry and principals get 403."""
    pid = client.post("/plans", json={}, headers=BOARD).json()["plan_id"]
    for h in (MINISTRY, PRINCIPAL_A, KAVITHA):
        assert client.post(f"/plans/{pid}/approve", json={}, headers=h).status_code == 403
        assert client.post(f"/plans/{pid}/override", json={"person_id": "kavitha", "post_id": "A|al_maths|ta|al",
                                                           "reason": "x"}, headers=h).status_code == 403
        assert client.post(f"/plans/{pid}/appeals/simulate", json={"teacher_id": "kavitha", "school_id": "C"},
                           headers=h).status_code == 403
    assert client.post("/plans", json={}, headers=MINISTRY).status_code == 403


# ----------------------------------------------------------------------------- letters


def test_letters_readable_only_by_own_teacher_after_release(client):
    """Principal and ministry cannot read a teacher's letter; the teacher's view hides the audit; audio is scoped."""
    pid = _approved_plan(client)
    assert client.post("/letters/generate", json={"plan_id": pid, "languages": ["en"]}, headers=BOARD).status_code == 200
    assert client.get(f"/letters/kavitha?plan_id={pid}", headers=KAVITHA).status_code == 404  # not released
    for h in (MINISTRY, PRINCIPAL_A):
        assert client.post("/letters/release", json={"plan_id": pid}, headers=h).status_code == 403
    assert client.post("/letters/release", json={"plan_id": pid}, headers=BOARD).status_code == 200
    mine = client.get(f"/letters/kavitha?plan_id={pid}", headers=KAVITHA)
    assert mine.status_code == 200 and "audit" not in mine.json()
    assert "audit" in client.get(f"/letters/kavitha?plan_id={pid}", headers=BOARD).json()
    for h in (MINISTRY, PRINCIPAL_A, SURESH, {}):
        assert client.get(f"/letters/kavitha?plan_id={pid}", headers=h).status_code == 403, h
        assert client.get(f"/letters/kavitha/audio?plan_id={pid}", headers=h).status_code == 403, h


def test_letter_generation_and_back_translate_staff_only(client):
    """Generate and back-translate refuse ministry and principals (board/admin/service only)."""
    for h in (MINISTRY, PRINCIPAL_A):
        assert client.post("/letters/generate", json={"plan_id": "x"}, headers=h).status_code == 403
        assert client.post("/letters/back-translate", json={"text": "abc", "language": "ta"},
                           headers=h).status_code == 403


# ----------------------------------------------------------------------------- intake


def test_intake_job_read_and_confirm_scoped(client):
    """Another teacher or another school's principal cannot read or confirm a teacher's intake job."""
    job = client.post("/intake/text", json={"teacher_id": "kavitha", "language": "en",
                                            "text": "I request a transfer to School B, my spouse works there."},
                      headers=KAVITHA).json()
    jid = job["id"]
    confirm = {"preferred_schools": ["B"], "reason": "spouse"}
    for h in (SURESH, PRINCIPAL_B, MINISTRY, {}):
        assert client.get(f"/intake/jobs/{jid}", headers=h).status_code == 403, h
        assert client.post(f"/intake/jobs/{jid}/confirm", json=confirm, headers=h).status_code == 403, h
    assert client.get(f"/intake/jobs/{jid}", headers=PRINCIPAL_A).status_code == 200
    assert client.post("/intake/text", json={"teacher_id": "kavitha", "text": "please move me"},
                       headers=MINISTRY).status_code == 403


def test_intake_job_route_does_not_serve_compile_jobs_to_teachers(client):
    """A compile job in the shared jobs collection has no teacher, so teachers and principals get 403."""
    get_store().put("jobs", "jcompile1", {"type": "compile", "status": "done", "circular_id": "c"})
    for h in (KAVITHA, PRINCIPAL_A):
        assert client.get("/intake/jobs/jcompile1", headers=h).status_code == 403


def test_intake_ocr_and_stt_refuse_another_teachers_upload(client, monkeypatch):
    """/intake/ocr and /intake/stt check the uploads/{teacher_id}/ prefix before touching storage."""
    monkeypatch.setenv("THULA_UPLOADS_BUCKET", "bkt")
    settings.cache_clear()
    other = {"uri": "gs://bkt/uploads/suresh/j1/form.jpg"}
    for path in ("/intake/ocr", "/intake/stt"):
        assert client.post(path, json=other, headers=KAVITHA).status_code == 403
        assert client.post(path, json=other, headers=PRINCIPAL_A).status_code == 403
        assert client.post(path, json=other).status_code == 403
        assert client.post(path, json={"uri": "gs://other-bkt/uploads/kavitha/j1/x"}, headers=KAVITHA).status_code == 422


def test_intake_guard_requires_sign_in(client):
    """The redaction guard refuses anonymous callers and serves any signed-in role."""
    body = {"text": "call 0771234567", "language": "en"}
    assert client.post("/intake/guard", json=body).status_code == 403
    assert client.post("/intake/guard", json=body, headers=MINISTRY).status_code == 200


# ----------------------------------------------------------------------------- compiler, rulebooks, ask


def test_ministry_reads_rulebooks_but_cannot_change_or_compile(client):
    """Ministry: rulebooks and agent checks read-only; uploads, compiles and rule edits are board-only."""
    assert client.get("/rulebooks/nttp-2007", headers=MINISTRY).status_code == 200
    assert client.post("/compiler/validate", json={"rule": {"rule_id": "x"}}, headers=MINISTRY).status_code == 200
    assert client.post("/rulebooks/nttp-2007/rules", json=[], headers=MINISTRY).status_code == 403
    assert client.post("/rulebooks/nttp-2007/rules/x/approve", json={}, headers=MINISTRY).status_code == 403
    assert client.post("/rulebooks/nttp-2007/rules/x/reject", json={"note": "n"}, headers=MINISTRY).status_code == 403
    assert client.get("/rulebooks/nttp-2007/rules/x/tests", headers=MINISTRY).status_code == 403
    assert client.post("/compiler/run", json={"circular_id": "c", "rulebook_id": "r"}, headers=MINISTRY).status_code == 403
    assert client.post("/circulars", headers=MINISTRY, data={"document": "d", "circular_no": "1", "language": "en"},
                       files={"file": ("c.pdf", b"%PDF-1.4", "application/pdf")}).status_code == 403
    assert client.get("/compiler/jobs/x", headers=MINISTRY).status_code == 403


def test_principal_and_teacher_have_no_rulebook_or_compiler_access(client):
    """Principals and teachers cannot read rulebooks or call the compiler checks."""
    for h in (PRINCIPAL_A, KAVITHA):
        assert client.get("/rulebooks", headers=h).status_code == 403
        assert client.get("/rulebooks/nttp-2007", headers=h).status_code == 403
        assert client.post("/compiler/validate", json={"rule": {"rule_id": "x"}}, headers=h).status_code == 403
        assert client.post("/compiler/quote-check", json={"rulebook_id": "nttp-2007", "rule_id": "x"},
                           headers=h).status_code == 403


def test_ask_and_fairness_refuse_principals_and_teachers(client):
    """Ask Thula and the fairness report are for board, ministry and admin only."""
    for h in (PRINCIPAL_A, KAVITHA, {}):
        assert client.post("/ask", json={"question": "how many vacancies?"}, headers=h).status_code == 403
        assert client.get("/fairness/any", headers=h).status_code == 403


def test_offline_assistant_session_of_another_caller_starts_fresh(client):
    """Locally (stub AI) a session id continues only for the same user, role and assistant."""
    sid = client.post("/assistant/sahaya/query", json={"message": "minimum years"}, headers=KAVITHA).json()["session_id"]
    again = client.post("/assistant/sahaya/query", json={"message": "and then?", "session_id": sid}, headers=KAVITHA)
    assert again.json()["session_id"] == sid
    for h in (SURESH, PRINCIPAL_A | {"X-Demo-User": "kavitha"}):
        r = client.post("/assistant/sahaya/query", json={"message": "x", "session_id": sid}, headers=h)
        assert r.status_code == 200 and r.json()["session_id"] != sid, h
    assert get_store().get("assistant_sessions", sid)["teacher_id"] == "kavitha"  # owner record not overwritten


# ----------------------------------------------------------------------------- audit log and admin reset


@pytest.mark.parametrize("headers,code", [(BOARD, 200), (ADMIN, 200), (MINISTRY, 403), (PRINCIPAL_A, 403),
                                          (KAVITHA, 403), ({}, 403)])
def test_audit_log_board_or_admin_only(client, headers, code):
    """GET /audit is readable by board and admin only."""
    assert client.get("/audit", headers=headers).status_code == code


def test_reset_demo_admin_or_service_only(client, tokens, monkeypatch):
    """POST /admin/reset-demo: board, ministry, principals and agents acting as board are refused."""
    calls = []
    monkeypatch.setattr(data_svc, "seed_demo", lambda st, **kw: calls.append(1) or {"ok": True})
    as_board = _bearer("sa-agents") | {"X-Thula-Role": "board"}
    for h in (BOARD, MINISTRY, PRINCIPAL_A, KAVITHA, {}, as_board, {"X-Firebase-Auth": "Bearer fb-board"}):
        assert client.post("/admin/reset-demo", headers=h).status_code == 403, h
    assert calls == []
    assert client.post("/admin/reset-demo", headers=ADMIN).status_code == 200
    assert client.post("/admin/reset-demo", headers=_bearer("sa-pipeline")).status_code == 200
    assert len(calls) == 2
