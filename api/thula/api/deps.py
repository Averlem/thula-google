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


def _verify_bearer(token: str) -> Principal:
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
        c = id_token.verify_oauth2_token(token, _google_request())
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
) -> Principal:
    if authorization and authorization.lower().startswith("bearer "):
        return _verify_bearer(authorization.split(" ", 1)[1])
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
                     h.get("x-demo-school"), h.get("x-demo-user"))


def get_principal(request) -> Principal:
    """Alias used by routes_ask (agents worker)."""
    return principal_from_request(request)
