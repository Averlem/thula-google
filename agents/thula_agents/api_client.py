"""Thin HTTP client from the agents to the Thula API (docs/api.md).

Who is calling:
- local: X-Demo-Role / X-Demo-Teacher / X-Demo-School headers (the API's local auth).
- cloud: the agents' service account proves itself with a Google ID token for the API audience, and passes the
  end user's verified role and ids as X-Thula-Role / X-Thula-Teacher / X-Thula-School. The API must accept these
  headers only from the thula-agents service account.
The end user's identity comes from session state written by the API when it opens the session
(`user:role`, `user:teacher_id`, `user:school_id`); the model never sets it.
"""

from __future__ import annotations

from typing import Any, Mapping

import httpx

from thula_agents.settings import agent_settings

ROLE_KEY, TEACHER_KEY, SCHOOL_KEY = "user:role", "user:teacher_id", "user:school_id"


class ApiError(RuntimeError):
    def __init__(self, status: int, detail: Any) -> None:
        super().__init__(f"API {status}: {detail}")
        self.status, self.detail = status, detail


def identity(state: Mapping[str, Any] | None) -> dict[str, str]:
    state = state or {}
    out = {"role": str(state.get(ROLE_KEY) or "public")}
    if state.get(TEACHER_KEY):
        out["teacher_id"] = str(state[TEACHER_KEY])
    if state.get(SCHOOL_KEY):
        out["school_id"] = str(state[SCHOOL_KEY])
    return out


def auth_headers(state: Mapping[str, Any] | None) -> dict[str, str]:
    s = agent_settings()
    who = identity(state)
    if s.mode != "cloud":
        h = {"X-Demo-Role": who["role"]}
        if "teacher_id" in who:
            h["X-Demo-Teacher"] = who["teacher_id"]
        if "school_id" in who:
            h["X-Demo-School"] = who["school_id"]
        return h
    import google.auth.transport.requests
    from google.oauth2 import id_token

    token = id_token.fetch_id_token(google.auth.transport.requests.Request(), s.api_url)
    h = {"Authorization": f"Bearer {token}", "X-Thula-Role": who["role"]}
    if "teacher_id" in who:
        h["X-Thula-Teacher"] = who["teacher_id"]
    if "school_id" in who:
        h["X-Thula-School"] = who["school_id"]
    return h


_transport: httpx.BaseTransport | None = None


def set_transport(t: httpx.BaseTransport | None) -> None:
    """Tests (and the local API) inject an in-process transport, e.g. httpx.ASGITransport/MockTransport."""
    global _transport
    _transport = t


def call(method: str, path: str, state: Mapping[str, Any] | None, *, params: dict[str, Any] | None = None,
         json: Any = None) -> Any:
    s = agent_settings()
    with httpx.Client(base_url=s.api_url, timeout=s.timeout_s, transport=_transport) as c:
        r = c.request(method, path, params={k: v for k, v in (params or {}).items() if v is not None},
                      json=json, headers=auth_headers(state))
    if r.status_code >= 400:
        try:
            detail = r.json()
        except ValueError:
            detail = r.text[:500]
        raise ApiError(r.status_code, detail)
    if not r.content:
        return {}
    if r.headers.get("content-type", "").startswith("application/json"):
        return r.json()
    return {"content_type": r.headers.get("content-type"), "bytes": len(r.content)}


def safe(fn):
    """Turn API errors into a tool result the model can read, instead of an exception."""
    import functools

    @functools.wraps(fn)
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except ApiError as e:
            return {"error": True, "status": e.status, "detail": e.detail}
        except httpx.HTTPError as e:
            return {"error": True, "status": 0, "detail": f"API unreachable: {type(e).__name__}"}

    return wrapper
