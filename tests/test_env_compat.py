"""Rename compat tests: SAMEEKSHA_* env vars with LADIP_* fallback.

The product was renamed LADIP -> Sameeksha (25 Dec 2026). A demo laptop
still carrying the old .env (LADIP_AUTH_SECRET etc.) must keep working
unchanged: new name wins when both are set, legacy name is honoured
otherwise, and demo logins accept both email domains.
"""
import pytest

from src import auth
from src.config import getenv_compat


@pytest.fixture(autouse=True)
def _clean_rename_env(monkeypatch):
    for name in ("SAMEEKSHA_AUTH_SECRET", "LADIP_AUTH_SECRET",
                 "SAMEEKSHA_DDINTER_DB", "LADIP_DDINTER_DB",
                 "SAMEEKSHA_OCR_WARMUP", "LADIP_OCR_WARMUP",
                 "SAMEEKSHA_WIDGET", "LADIP_WIDGET"):
        monkeypatch.delenv(name, raising=False)


# ---------------------------------------------------------------- helper

def test_getenv_compat_new_name_wins(monkeypatch):
    monkeypatch.setenv("SAMEEKSHA_WIDGET", "new")
    monkeypatch.setenv("LADIP_WIDGET", "old")
    assert getenv_compat("WIDGET") == "new"


def test_getenv_compat_legacy_fallback(monkeypatch):
    monkeypatch.setenv("LADIP_WIDGET", "old")
    assert getenv_compat("WIDGET") == "old"


def test_getenv_compat_blank_new_name_does_not_mask_legacy(monkeypatch):
    monkeypatch.setenv("SAMEEKSHA_WIDGET", "  ")
    monkeypatch.setenv("LADIP_WIDGET", "old")
    assert getenv_compat("WIDGET") == "old"


def test_getenv_compat_default_when_unset():
    assert getenv_compat("WIDGET", "fallback-default") == "fallback-default"
    assert getenv_compat("WIDGET") == ""


# ------------------------------------------------------------ auth secret

def test_auth_secret_legacy_env_fallback(monkeypatch):
    monkeypatch.setenv("LADIP_AUTH_SECRET", "legacy-secret")
    assert auth._resolve_auth_secret() == b"legacy-secret"


def test_auth_secret_new_env_wins_over_legacy(monkeypatch):
    monkeypatch.setenv("SAMEEKSHA_AUTH_SECRET", "new-secret")
    monkeypatch.setenv("LADIP_AUTH_SECRET", "legacy-secret")
    assert auth._resolve_auth_secret() == b"new-secret"


def test_auth_secret_ephemeral_when_unset():
    # Generated, non-empty; sessions die on restart (documented demo mode).
    assert auth._resolve_auth_secret()


# ------------------------------------------------------------- demo login

@pytest.fixture()
def auth_db(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "AUTH_DB_PATH", tmp_path / "auth.db")
    auth.init_auth_db()
    return tmp_path / "auth.db"


def test_demo_login_new_and_legacy_email_domains(auth_db):
    for ident in ("ramesh", "ramesh@sameeksha.health", "ramesh@ladip.health"):
        profile = auth.authenticate(ident, "ramesh1234")
        assert profile is not None, ident
        assert profile["email"] == "ramesh@sameeksha.health"
    assert auth.authenticate("ramesh@ladip.health", "wrong") is None
    assert auth.find_account("sunita@ladip.health")["username"] == "sunita"


def test_init_auth_db_migrates_legacy_email_rows(auth_db):
    import sqlite3

    with sqlite3.connect(auth_db) as conn:
        conn.execute(
            "UPDATE demo_users SET email = replace(email, "
            "'@sameeksha.health', '@ladip.health')")
        conn.commit()
    auth.init_auth_db()  # idempotent; migrates rows back
    profile = auth.authenticate("kavitha@ladip.health", "kavitha1234")
    assert profile is not None
    assert profile["email"] == "kavitha@sameeksha.health"


# ---------------------------------------------- other env fallback points

def test_ddinter_default_path_legacy_env_fallback(tmp_path, monkeypatch):
    from src.ddinter.store import _default_db_path

    monkeypatch.setenv("LADIP_DDINTER_DB", str(tmp_path / "legacy.db"))
    assert _default_db_path() == tmp_path / "legacy.db"
    monkeypatch.setenv("SAMEEKSHA_DDINTER_DB", str(tmp_path / "new.db"))
    assert _default_db_path() == tmp_path / "new.db"


def test_ocr_warmup_legacy_env_fallback(monkeypatch):
    from src import api_ocr

    assert api_ocr._warmup_disabled() is False
    monkeypatch.setenv("LADIP_OCR_WARMUP", "0")
    assert api_ocr._warmup_disabled() is True
    monkeypatch.setenv("SAMEEKSHA_OCR_WARMUP", "1")  # new name wins
    assert api_ocr._warmup_disabled() is False
