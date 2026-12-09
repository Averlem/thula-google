"""App Check verification for browser (Firebase user) traffic, and per-caller rate limits on expensive endpoints."""

import logging
import sys
import types

import pytest
from fastapi.testclient import TestClient

from thula.api import deps, ratelimit
from thula.api.app import app
from thula.config import settings
from thula.service import data as data_svc
from thula.store import MemoryStore, set_store
from test_core_api import TINY

USER = {"X-Firebase-Auth": "Bearer user-token"}  # how the browser sends its Firebase ID token behind IAP
SERVICE = {"Authorization": "Bearer svc-token"}


class FakeFirebase:
    """Stands in for firebase_admin (+ app_check): records init and verify calls."""

    def __init__(self) -> None:
        self.inits: list[dict] = []
        self.verified: list[tuple[str, object]] = []
        self.apps: dict[str, object] = {}
        fa = types.ModuleType("firebase_admin")
        ac = types.ModuleType("firebase_admin.app_check")

        def get_app(name="[DEFAULT]"):
            if name not in self.apps:
                raise ValueError("no app")
            return self.apps[name]

        def initialize_app(credential=None, options=None, name="[DEFAULT]"):
            self.inits.append({"options": options, "name": name})
            self.apps[name] = object()
            return self.apps[name]

        def verify_token(token, app=None):
            self.verified.append((token, app))
            if token != "good-appcheck":
                raise ValueError("Verifying App Check token failed")
            return {"sub": "1:123:web:abc", "app_id": "1:123:web:abc"}

        fa.get_app, fa.initialize_app, fa.app_check = get_app, initialize_app, ac
        ac.verify_token = verify_token
        self.modules = {"firebase_admin": fa, "firebase_admin.app_check": ac}


@pytest.fixture()
def fb(monkeypatch):
    f = FakeFirebase()
    for k, m in f.modules.items():
        monkeypatch.setitem(sys.modules, k, m)
    monkeypatch.setattr(deps, "_firebase_app_cache", [])

    def fake_bearer(token, host=None):
        return {"user-token": deps.Principal("teacher", "uid-k", "kavitha", None),
                "svc-token": deps.Principal("service", "thula-pipeline@p.iam.gserviceaccount.com")}[token]

    monkeypatch.setattr(deps, "_verify_bearer", fake_bearer)
    return f


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("THULA_MODE", "local")
    monkeypatch.delenv("THULA_APPCHECK", raising=False)
    monkeypatch.delenv("THULA_RATELIMIT", raising=False)
    settings.cache_clear()
    ratelimit.reset()
    st = MemoryStore()
    set_store(st)
    data_svc.seed_demo(st, data=TINY)
    yield TestClient(app)
    settings.cache_clear()
    ratelimit.reset()


def _mode(monkeypatch, value):
    monkeypatch.setenv("THULA_APPCHECK", value)
    settings.cache_clear()


# ----------------------------------------------------------------------------- App Check


def test_default_mode_off_locally_monitor_in_cloud(monkeypatch):
    monkeypatch.delenv("THULA_APPCHECK", raising=False)
    monkeypatch.setenv("THULA_MODE", "local")
    settings.cache_clear()
    assert deps.appcheck_mode() == "off"
    monkeypatch.setenv("THULA_MODE", "cloud")
    settings.cache_clear()
    assert deps.appcheck_mode() == "monitor"
    monkeypatch.setenv("THULA_APPCHECK", "enforce")
    settings.cache_clear()
    assert deps.appcheck_mode() == "enforce"
    monkeypatch.setenv("THULA_APPCHECK", "bogus")  # unknown value falls back to the mode default
    settings.cache_clear()
    assert deps.appcheck_mode() == "monitor"
    settings.cache_clear()


def test_off_never_verifies(client, fb):
    assert client.get("/teachers/kavitha", headers=USER).status_code == 200
    assert client.get("/teachers/kavitha", headers=USER | {"X-Firebase-AppCheck": "junk"}).status_code == 200
    assert fb.verified == [] and fb.inits == []


def test_monitor_logs_but_allows(client, fb, monkeypatch, caplog):
    _mode(monkeypatch, "monitor")
    with caplog.at_level(logging.WARNING, logger="thula.api.deps"):
        assert client.get("/teachers/kavitha", headers=USER).status_code == 200
        assert client.get("/teachers/kavitha", headers=USER | {"X-Firebase-AppCheck": "junk"}).status_code == 200
    msgs = [r.getMessage() for r in caplog.records]
    assert any("missing" in m and "monitor" in m for m in msgs), msgs
    assert any("invalid (ValueError)" in m and "monitor" in m for m in msgs), msgs
    assert not any("junk" in m for m in msgs)  # the token itself is never logged
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="thula.api.deps"):
        r = client.get("/teachers/kavitha", headers=USER | {"X-Firebase-AppCheck": "good-appcheck"})
    assert r.status_code == 200 and not caplog.records
    assert [t for t, _ in fb.verified] == ["junk", "good-appcheck"]


def test_enforce_rejects_missing_or_invalid(client, fb, monkeypatch):
    _mode(monkeypatch, "enforce")
    assert client.get("/teachers/kavitha", headers=USER).status_code == 401
    assert client.get("/teachers/kavitha", headers=USER | {"X-Firebase-AppCheck": "junk"}).status_code == 401
    ok = USER | {"X-Firebase-AppCheck": "good-appcheck"}
    assert client.get("/teachers/kavitha", headers=ok).status_code == 200
    # the same token in Authorization (non-IAP deployments) is checked the same way
    assert client.get("/teachers/kavitha", headers={"Authorization": "Bearer user-token"}).status_code == 401
    assert client.get("/teachers/kavitha", headers={"Authorization": "Bearer user-token",
                                                    "X-Firebase-AppCheck": "good-appcheck"}).status_code == 200
    # routers that read the raw Request (compiler) go through the same check
    rule = {"rule": {"rule_id": "x"}}
    assert client.post("/compiler/validate", json=rule, headers=USER).status_code == 401


def test_firebase_app_initialised_once_with_project(client, fb, monkeypatch):
    _mode(monkeypatch, "enforce")
    ok = USER | {"X-Firebase-AppCheck": "good-appcheck"}
    for _ in range(3):
        assert client.get("/teachers/kavitha", headers=ok).status_code == 200
    assert len(fb.inits) == 1
    assert fb.inits[0]["options"] == {"projectId": settings().project}
    apps = {id(a) for _, a in fb.verified}
    assert len(apps) == 1 and None not in {a for _, a in fb.verified}


def test_service_accounts_and_demo_headers_are_exempt(client, fb, monkeypatch):
    _mode(monkeypatch, "enforce")
    assert client.get("/teachers/kavitha", headers=SERVICE).status_code == 200
    demo = {"X-Demo-Role": "teacher", "X-Demo-Teacher": "kavitha"}
    assert client.get("/teachers/kavitha", headers=demo).status_code == 200
    assert fb.verified == []


# ----------------------------------------------------------------------------- rate limits


def test_token_bucket_refills():
    b = ratelimit.TokenBucket(2, 1 / 30)  # 2 per minute
    assert b.take("k", now=0) == 0 and b.take("k", now=0) == 0
    assert b.take("k", now=0) == pytest.approx(30)
    assert b.take("other", now=0) == 0  # per key
    assert b.take("k", now=31) == 0  # one token back after 30 s
    assert ratelimit.parse_limit("10/60") == (10, pytest.approx(1 / 6))
    with pytest.raises(ValueError):
        ratelimit.parse_limit("0/60")


def test_rate_limit_off_by_default_locally(client):
    teacher = {"X-Demo-Role": "teacher", "X-Demo-Teacher": "kavitha"}
    for _ in range(40):
        assert client.post("/assistant/nope/query", json={"message": "hi"}, headers=teacher).status_code == 404


def test_rate_limit_429_with_retry_after(client, monkeypatch):
    monkeypatch.setenv("THULA_RATELIMIT", "on")
    monkeypatch.setenv("THULA_RATELIMIT_AI", "2/60")
    a = {"X-Demo-Role": "teacher", "X-Demo-Teacher": "kavitha", "X-Demo-User": "u-a"}
    b = {"X-Demo-Role": "teacher", "X-Demo-Teacher": "suresh", "X-Demo-User": "u-b"}
    body = {"message": "hi"}
    assert [client.post("/assistant/nope/query", json=body, headers=a).status_code for _ in range(2)] == [404, 404]
    r = client.post("/assistant/nope/query", json=body, headers=a)
    assert r.status_code == 429
    assert 1 <= int(r.headers["Retry-After"]) <= 30
    # same group, same caller: /ask shares the "ai" bucket
    assert client.post("/ask", json={"question": "how many?"}, headers=a).status_code == 429
    # another caller has their own bucket
    assert client.post("/assistant/nope/query", json=body, headers=b).status_code == 404


def test_rate_limit_groups_are_separate_and_services_exempt(client, fb, monkeypatch):
    monkeypatch.setenv("THULA_RATELIMIT", "on")
    monkeypatch.setenv("THULA_RATELIMIT_SOLVE", "1/60")
    board = {"X-Demo-Role": "board", "X-Demo-User": "b1"}
    appeal = {"teacher_id": "kavitha", "school_id": "A"}
    first = client.post("/plans/none/appeals/simulate", json=appeal, headers=board)
    assert first.status_code != 429
    assert client.post("/plans/none/appeals/simulate", json=appeal, headers=board).status_code == 429
    assert client.post("/scenarios", json={"base_plan_id": "none"}, headers=board).status_code == 429
    # the intake group is untouched
    teacher = {"X-Demo-Role": "teacher", "X-Demo-Teacher": "kavitha"}
    assert client.post("/intake/ocr", json={"uri": "x"}, headers=teacher).status_code != 429
    # our own service accounts (scheduler, pipeline) are not limited
    for _ in range(3):
        assert client.post("/plans/none/appeals/simulate", json=appeal, headers=SERVICE).status_code != 429
