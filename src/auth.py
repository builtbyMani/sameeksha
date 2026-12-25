"""Backend-authoritative authentication for Sameeksha.

Security model (demo-grade, honest):
- Demo account passwords are stored SERVER-SIDE as PBKDF2-HMAC-SHA256 hashes.
  The client bundle contains no passwords and no password hashes.
- The auth decision is made by the server. The client only holds an
  HMAC-signed session token it cannot forge.
- Tokens are stateless (no server session store) and expire after 12 hours.

This is intentionally demo-grade: the 5 demo credentials are public by
design (shown on the login screen for jury demonstrations). What was fixed
is the mechanism: previously the browser compared plaintext passwords
shipped in the JS bundle and minted its own "session" in localStorage,
so anyone could bypass login with devtools. Now only the server can mint
a valid token.

Production hardening (out of scope for the demo): per-user roles/RBAC,
rate-limited login, Argon2id, refresh-token rotation, audit logging.
"""
import base64
import hashlib
import hmac
import json
import logging
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Dict, Optional

logger = logging.getLogger(__name__)

from src.config import DATA_DIR, getenv_compat

AUTH_DB_PATH = DATA_DIR / "auth.db"
TOKEN_TTL_SECONDS = 12 * 3600
_PBKDF2_ITERATIONS = 200_000

def _resolve_auth_secret() -> bytes:
    """SAMEEKSHA_AUTH_SECRET, with legacy LADIP_AUTH_SECRET fallback so a
    demo laptop still carrying the old .env keeps stable sessions."""
    secret = getenv_compat("AUTH_SECRET")
    if not secret:
        secret = secrets.token_hex(32)
        logger.warning(
            "SAMEEKSHA_AUTH_SECRET not set: using an ephemeral signing "
            "secret. Sessions will not survive a server restart. Set "
            "SAMEEKSHA_AUTH_SECRET in the environment for stable sessions "
            "(legacy LADIP_AUTH_SECRET is also honoured)."
        )
    return secret.encode("utf-8")


AUTH_SECRET = _resolve_auth_secret()

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS demo_users (
    username TEXT PRIMARY KEY,
    patient_id TEXT NOT NULL,
    email TEXT NOT NULL,
    display_name TEXT NOT NULL,
    clinical_tag TEXT NOT NULL DEFAULT '',
    medications_summary TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""

# Demo cohort credentials. These are PUBLIC by design (printed on the login
# screen for jury demonstrations). Security comes from server-side
# verification + signed tokens, not from credential secrecy.
DEMO_ACCOUNTS = [
    {
        "username": "ramesh",
        "patient_id": "PT_BLEED_001",
        "email": "ramesh@sameeksha.health",
        "display_name": "Ramesh Sharma",
        "clinical_tag": "68M • AFib & Osteoarthritis",
        "medications_summary": "Warfarin 5mg (8:00 AM), Aspirin 81mg (8:00 AM), Ibuprofen 400mg (1:00 PM)",
        "password": "ramesh1234",
    },
    {
        "username": "sunita",
        "patient_id": "PT_STATIN_002",
        "email": "sunita@sameeksha.health",
        "display_name": "Sunita Patel",
        "clinical_tag": "62F • Dyslipidemia & Arrhythmia",
        "medications_summary": "Simvastatin 40mg (10:00 PM), Amiodarone 200mg (8:00 AM), Amlodipine 5mg (8:00 AM)",
        "password": "sunita1234",
    },
    {
        "username": "kavitha",
        "patient_id": "PT_MTX_003",
        "email": "kavitha@sameeksha.health",
        "display_name": "Kavitha Reddy",
        "clinical_tag": "54F • Rheumatoid Arthritis",
        "medications_summary": "Methotrexate 15mg (8:00 AM), Bactrim DS (8:00 AM & 7:00 PM), Naproxen 500mg (1:00 PM)",
        "password": "kavitha1234",
    },
    {
        "username": "arjun",
        "patient_id": "PT_CARDIO_005",
        "email": "arjun@sameeksha.health",
        "display_name": "Arjun Nair",
        "clinical_tag": "59M • Post-PCI Coronary Stent",
        "medications_summary": "Clopidogrel 75mg (8:00 AM), Omeprazole 20mg (8:00 AM), Atorvastatin 40mg (10:00 PM)",
        "password": "arjun1234",
    },
    {
        "username": "rajesh",
        "patient_id": "PT_STABLE_004",
        "email": "rajesh@sameeksha.health",
        "display_name": "Rajesh Varma",
        "clinical_tag": "71M • 2-Yr Stable Hypertension",
        "medications_summary": "Lisinopril 10mg (8:00 AM), Metformin 500mg (8:00 AM & 7:00 PM), Atorvastatin 20mg (10:00 PM)",
        "password": "rajesh1234",
    },
]


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def hash_password(password: str) -> str:
    """PBKDF2-HMAC-SHA256 with per-user salt. Returns 'salt_hex$hash_hex'."""
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"{salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Constant-time password verification."""
    try:
        salt_hex, hash_hex = stored.split("$", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
    except (ValueError, TypeError):
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return hmac.compare_digest(dk, expected)


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(AUTH_DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


# Demo emails moved @ladip.health -> @sameeksha.health in the rename.
# Login still accepts the legacy domain (older web/mobile builds and
# printed demo cards carry it); stored rows are migrated on init.
_LEGACY_EMAIL_DOMAIN = "@ladip.health"
_EMAIL_DOMAIN = "@sameeksha.health"


def _login_variants(clean: str) -> tuple:
    """Username/email lookup variants incl. the legacy email domain."""
    if clean.endswith(_EMAIL_DOMAIN):
        return (clean, clean[: -len(_EMAIL_DOMAIN)] + _LEGACY_EMAIL_DOMAIN)
    if clean.endswith(_LEGACY_EMAIL_DOMAIN):
        return (clean, clean[: -len(_LEGACY_EMAIL_DOMAIN)] + _EMAIL_DOMAIN)
    return (clean,)


def init_auth_db() -> None:
    """Create the demo_users table and seed the demo cohort (idempotent)."""
    with _get_conn() as conn:
        conn.executescript(SCHEMA_SQL)
        # Rename migration: pre-rename auth.db rows carry @ladip.health.
        conn.execute(
            "UPDATE demo_users SET email = replace(email, ?, ?) "
            "WHERE email LIKE '%' || ?",
            (_LEGACY_EMAIL_DOMAIN, _EMAIL_DOMAIN, _LEGACY_EMAIL_DOMAIN),
        )
        conn.commit()
        existing = conn.execute("SELECT COUNT(*) FROM demo_users").fetchone()[0]
        if existing == 0:
            now = time.strftime("%Y-%m-%dT%H:%M:%S")
            for acc in DEMO_ACCOUNTS:
                conn.execute(
                    """INSERT INTO demo_users
                       (username, patient_id, email, display_name, clinical_tag,
                        medications_summary, password_hash, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        acc["username"],
                        acc["patient_id"],
                        acc["email"],
                        acc["display_name"],
                        acc["clinical_tag"],
                        acc["medications_summary"],
                        hash_password(acc["password"]),
                        now,
                    ),
                )
            conn.commit()
            logger.info("Seeded %d demo auth accounts.", len(DEMO_ACCOUNTS))


def find_account(username_or_email: str) -> Optional[Dict]:
    """Look up a demo account by username or email. Never returns the hash."""
    clean = (username_or_email or "").strip().lower()
    if not clean:
        return None
    variants = _login_variants(clean)
    placeholders = ",".join("?" * len(variants))
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT username, patient_id, email, display_name, clinical_tag,"
            f" medications_summary FROM demo_users WHERE username = ? OR email IN ({placeholders})",
            (clean, *variants),
        ).fetchone()
        return dict(row) if row else None


def authenticate(username_or_email: str, password: str) -> Optional[Dict]:
    """Verify credentials server-side. Returns the public account profile or None."""
    clean = (username_or_email or "").strip().lower()
    if not clean or not password:
        return None
    variants = _login_variants(clean)
    placeholders = ",".join("?" * len(variants))
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT username, patient_id, email, display_name, clinical_tag,"
            " medications_summary, password_hash FROM demo_users"
            f" WHERE username = ? OR email IN ({placeholders})",
            (clean, *variants),
        ).fetchone()
    if not row:
        return None
    if not verify_password(password, row["password_hash"]):
        return None
    return {
        "username": row["username"],
        "patient_id": row["patient_id"],
        "email": row["email"],
        "display_name": row["display_name"],
        "clinical_tag": row["clinical_tag"],
        "medications_summary": row["medications_summary"],
    }


def create_access_token(patient_id: str, username: str) -> str:
    now = int(time.time())
    payload = {
        "sub": patient_id,
        "username": username,
        "iat": now,
        "exp": now + TOKEN_TTL_SECONDS,
    }
    body = _b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = _b64encode(hmac.new(AUTH_SECRET, body.encode("ascii"), hashlib.sha256).digest())
    return f"{body}.{sig}"


def verify_token(token: str) -> Optional[Dict]:
    """Verify an HMAC-signed session token. Returns the payload or None."""
    try:
        body, sig = token.split(".", 1)
        expected = _b64encode(hmac.new(AUTH_SECRET, body.encode("ascii"), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(_b64decode(body).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        if not payload.get("sub"):
            return None
        return payload
    except (ValueError, TypeError, KeyError):
        return None
