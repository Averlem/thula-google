"""THULA_REQUIRE_MFA_ROLES: chosen roles need a token from a two-step (TOTP) sign-in."""

import pytest
from fastapi import HTTPException
from google.oauth2 import id_token

from thula.api import deps
from thula.config import settings


def _claims(role, second=None):
    c = {"role": role, "user_id": "u1", "firebase": {"sign_in_provider": "password"}}
    if second:
        c["firebase"]["sign_in_second_factor"] = second
    return c


@pytest.fixture()
def mfa_roles(monkeypatch):
    monkeypatch.setenv("THULA_REQUIRE_MFA_ROLES", "board, admin")
    settings.cache_clear()
    yield
    settings.cache_clear()


def test_required_role_without_second_factor_is_refused(mfa_roles, monkeypatch):
    monkeypatch.setattr(id_token, "verify_firebase_token", lambda *a, **k: _claims("board"))
    with pytest.raises(HTTPException) as e:
        deps._verify_bearer("t")
    assert e.value.status_code == 403 and "two-step" in e.value.detail


def test_required_role_with_totp_and_other_roles_pass(mfa_roles, monkeypatch):
    monkeypatch.setattr(id_token, "verify_firebase_token", lambda *a, **k: _claims("board", "totp"))
    assert deps._verify_bearer("t").role == "board"
    monkeypatch.setattr(id_token, "verify_firebase_token", lambda *a, **k: _claims("teacher"))
    assert deps._verify_bearer("t").role == "teacher"


def test_off_by_default(monkeypatch):
    monkeypatch.delenv("THULA_REQUIRE_MFA_ROLES", raising=False)
    settings.cache_clear()
    monkeypatch.setattr(id_token, "verify_firebase_token", lambda *a, **k: _claims("admin"))
    assert settings().require_mfa_roles == () and deps._verify_bearer("t").role == "admin"
    settings.cache_clear()
