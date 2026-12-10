"""Shared request dependencies: who is calling, and what they may do.

Cloud: Firebase ID token (X-Firebase-Auth: Bearer, preferred; or Authorization: Bearer) with custom claims role /
teacher_id / school_id, or a Google-signed OIDC token from one of our own service accounts (Cloud Scheduler, agents).
Local: X-Demo-Role / X-Demo-Teacher / X-Demo-School headers. No credentials -> public.

App Check: requests signed in with a Firebase *user* token (browser traffic) may also carry X-Firebase-AppCheck,
verified with firebase_admin.app_check. THULA_APPCHECK = off | monitor (verify, log failures, allow) | enforce
(401 when missing or invalid); default off in local mode, monitor in cloud mode. Our service accounts (Google
OIDC) and local demo headers are never checked.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from functools import lru_cache

from fastapi import Depends, Header, HTTPException

from thula.config import settings

log = logging.getLogger("thula.api.deps")

ROLES = ("public", "teacher", "principal", "board", "ministry", "admin", "service")


@dataclass(frozen=True)
class Principal:
    role: str
    uid: str = "anonymous"
    teacher_id: str | None = None
    school_id: str | None = None

    @property
    def actor(self) -> str:
        return f"{self.role}:{self.uid}"


@lru_cache(maxsize=1)
def _google_request():
    import google.auth.transport.requests

    return google.auth.transport.requests.Request()


def require_second_factor(role: str, claims: dict) -> None:
    """THULA_REQUIRE_MFA_ROLES (e.g. "board,admin"): those roles need a token from a two-step sign-in. Firebase puts
    the second factor used (e.g. "totp") in the token's firebase.sign_in_second_factor claim."""
    if role in settings().require_mfa_roles and not (claims.get("firebase") or {}).get("sign_in_second_factor"):
        raise HTTPException(403, "two-step verification is required for this role: set it up, then sign in again")


def _verify_bearer(token: str, host: str | None = None) -> Principal:
    from google.oauth2 import id_token

    s = settings()
    c = None
    try:  # Firebase user
        c = id_token.verify_firebase_token(token, _google_request(), audience=s.project)
    except Exception:  # noqa: BLE001 - try the next token type
        pass
    if c:
        role = c.get("role", "public")
        if role not in ROLES or role == "service":
            role = "public"
        require_second_factor(role, c)
        return Principal(role, c.get("user_id") or c.get("sub", "?"), c.get("teacher_id"), c.get("school_id"))
    try:  # our own service accounts (scheduler, agents, pipeline) via Google OIDC
        # Audience = this service's own URL (the Scheduler job and the agents call the Cloud Run URL directly),
        # so a token our service account minted for some other service is not accepted here.
        c = id_token.verify_oauth2_token(token, _google_request(), audience=f"https://{host}" if host else None)
        if not host:
            raise ValueError("no host to check the audience against")
        email = c.get("email", "")
        if c.get("email_verified") and email.endswith(f"@{s.project}.iam.gserviceaccount.com") \
                and email.split("@")[0] in ("thula-pipeline", "thula-agents", "thula-api"):
            return Principal("service", email)
    except Exception:  # noqa: BLE001
        pass
    raise HTTPException(401, "invalid credentials")


APPCHECK_MODES = ("off", "monitor", "enforce")
_FIREBASE_APP_NAME = "thula-appcheck"
_firebase_lock = threading.Lock()
_firebase_app_cache: list = []


def appcheck_mode() -> str:
    s = settings()
    mode = (getattr(s, "appcheck", "") or "").strip().lower()
    if mode in APPCHECK_MODES:
        return mode
    if mode:
        log.warning("THULA_APPCHECK=%r is not one of %s; using the default for this mode", mode, APPCHECK_MODES)
    return "monitor" if getattr(s, "mode", "local") == "cloud" else "off"


def _firebase_app():
    """One firebase_admin app per process (initialised on first use, reused after; thread-safe)."""
    if _firebase_app_cache:
        return _firebase_app_cache[0]
    with _firebase_lock:
        if not _firebase_app_cache:
            import firebase_admin

            try:
                app = firebase_admin.get_app(_FIREBASE_APP_NAME)
            except ValueError:  # not initialised yet
                # App Check verification needs only the project id (no credential is used for it).
                app = firebase_admin.initialize_app(options={"projectId": settings().project},
                                                    name=_FIREBASE_APP_NAME)
            _firebase_app_cache.append(app)
    return _firebase_app_cache[0]


def _verify_app_check(token: str) -> dict:
    from firebase_admin import app_check

    return app_check.verify_token(token, app=_firebase_app())


def _check_app_check(token: str | None, p: Principal) -> None:
    """Called only for Firebase user principals. Raises 401 in enforce mode; logs in monitor mode."""
    mode = appcheck_mode()
    if mode == "off":
        return
    reason = None
    if not token:
        reason = "missing"
    else:
        try:
            _verify_app_check(token)
        except Exception as e:  # noqa: BLE001 - ValueError for bad tokens, anything else for key fetch etc.
            reason = f"invalid ({type(e).__name__})"
    if reason is None:
        return
    if mode == "enforce":
        log.warning("App Check token %s for %s: request refused", reason, p.actor)
        raise HTTPException(401, "App Check token missing or invalid")
    log.warning("App Check token %s for %s (monitor mode: allowed)", reason, p.actor)


def principal(
    authorization: str | None = Header(default=None),
    x_demo_role: str | None = Header(default=None),
    x_demo_teacher: str | None = Header(default=None),
    x_demo_school: str | None = Header(default=None),
    x_demo_user: str | None = Header(default=None),
    x_thula_role: str | None = Header(default=None),
    x_thula_teacher: str | None = Header(default=None),
    x_thula_school: str | None = Header(default=None),
    host: str | None = Header(default=None),
    x_firebase_auth: str | None = Header(default=None),
    x_firebase_appcheck: str | None = Header(default=None),
) -> Principal:
    # Behind Identity-Aware Proxy (or Cloud Run's own IAM check) the Authorization header belongs to that layer, so
    # the end user's Firebase ID token travels in X-Firebase-Auth and takes precedence when present. Both are
    # verified the same way; service accounts (scheduler, agents) send only Authorization.
    if x_firebase_auth:
        authorization = x_firebase_auth if x_firebase_auth.lower().startswith("bearer ") else f"Bearer {x_firebase_auth}"
    if authorization and authorization.lower().startswith("bearer "):
        p = _verify_bearer(authorization.split(" ", 1)[1], host)
        if p.role != "service":  # a Firebase user (browser); service accounts are exempt from App Check
            _check_app_check(x_firebase_appcheck, p)
        # The agents service acts for the signed-in end user and forwards who that is. These headers are trusted
        # only from that one service account (Agent Engine verified the user's Firebase token before calling).
        if p.role == "service" and p.uid.startswith("thula-agents@") and x_thula_role:
            if x_thula_role not in ROLES or x_thula_role in ("service", "admin"):
                raise HTTPException(400, f"agents may not act as role {x_thula_role}")
            return Principal(x_thula_role, f"agent-for:{x_thula_teacher or x_thula_school or x_thula_role}",
                             x_thula_teacher, x_thula_school)
        return p
    if settings().mode == "local" and x_demo_role:
        if x_demo_role not in ROLES:
            raise HTTPException(400, f"unknown role {x_demo_role}")
        return Principal(x_demo_role, x_demo_user or f"demo-{x_demo_role}", x_demo_teacher, x_demo_school)
    return Principal("public")


def require(*roles: str):
    """Dependency factory: allow only these roles (admin and service are always allowed)."""
    allowed = set(roles) | {"admin", "service"}

    def dep(p: Principal = Depends(principal)) -> Principal:
        if p.role not in allowed:
            raise HTTPException(403, f"role '{p.role}' may not do this")
        return p

    return dep


def principal_from_request(request) -> Principal:
    """For routers that read headers off the raw Request (compiler worker). Reuses the principal already built
    for this request (thula.api.ratelimit stores it on request.state) so a token is verified once."""
    cached = getattr(getattr(request, "state", None), "thula_principal", None)
    if isinstance(cached, Principal):
        return cached
    h = request.headers
    p = principal(h.get("authorization"), h.get("x-demo-role"), h.get("x-demo-teacher"),
                  h.get("x-demo-school"), h.get("x-demo-user"), h.get("x-thula-role"),
                  h.get("x-thula-teacher"), h.get("x-thula-school"), h.get("host"), h.get("x-firebase-auth"),
                  h.get("x-firebase-appcheck"))
    if getattr(request, "state", None) is not None:
        request.state.thula_principal = p
    return p


def get_principal(request) -> Principal:
    """Alias used by routes_ask (agents worker)."""
    return principal_from_request(request)
