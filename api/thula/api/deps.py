"""Shared request dependencies: who is calling, and what they may do.

Cloud: Firebase ID token (Authorization: Bearer) with custom claims role / teacher_id / school_id, or a
Google-signed OIDC token from one of our own service accounts (Cloud Scheduler, agents).
Local: X-Demo-Role / X-Demo-Teacher / X-Demo-School headers. No credentials -> public.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from fastapi import Depends, Header, HTTPException

from thula.config import settings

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


def _verify_bearer(token: str, host: str | None = None) -> Principal:
    from google.oauth2 import id_token

    s = settings()
    try:  # Firebase user
        c = id_token.verify_firebase_token(token, _google_request(), audience=s.project)
        role = c.get("role", "public")
        if role not in ROLES or role == "service":
            role = "public"
        return Principal(role, c.get("user_id") or c.get("sub", "?"), c.get("teacher_id"), c.get("school_id"))
    except Exception:  # noqa: BLE001 - try the next token type
        pass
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
) -> Principal:
    # Behind Identity-Aware Proxy the browser keeps Authorization free for IAP and sends its Firebase ID token in
    # X-Firebase-Auth instead; both are verified the same way.
    if not (authorization and authorization.lower().startswith("bearer ")) and x_firebase_auth:
        authorization = x_firebase_auth if x_firebase_auth.lower().startswith("bearer ") else f"Bearer {x_firebase_auth}"
    if authorization and authorization.lower().startswith("bearer "):
        p = _verify_bearer(authorization.split(" ", 1)[1], host)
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
    """For routers that read headers off the raw Request (compiler worker)."""
    h = request.headers
    return principal(h.get("authorization"), h.get("x-demo-role"), h.get("x-demo-teacher"),
                     h.get("x-demo-school"), h.get("x-demo-user"), h.get("x-thula-role"),
                     h.get("x-thula-teacher"), h.get("x-thula-school"), h.get("host"), h.get("x-firebase-auth"))


def get_principal(request) -> Principal:
    """Alias used by routes_ask (agents worker)."""
    return principal_from_request(request)
