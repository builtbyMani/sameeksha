"""Configuration settings and environment variables for Sameeksha.

Env vars use the SAMEEKSHA_* prefix (renamed from LADIP). The legacy
LADIP_* names are still honoured as a fallback — new name wins when
both are set — so existing demo-laptop .env files keep working
unchanged. See getenv_compat().
"""
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()


def getenv_compat(suffix: str, default: str = "") -> str:
    """Read SAMEEKSHA_<suffix>, falling back to legacy LADIP_<suffix>.

    Empty/whitespace-only counts as unset on both names, so a blank
    new-name entry in a copied .env cannot mask a working legacy value.
    """
    value = os.getenv(f"SAMEEKSHA_{suffix}", "").strip()
    if value:
        return value
    value = os.getenv(f"LADIP_{suffix}", "").strip()
    return value if value else default

BASE_DIR = Path(__file__).resolve().parent.parent
_data_env = os.getenv("DATA_DIR", "data").strip()
if _data_env.startswith("/") and not Path(_data_env).exists():
    DATA_DIR = BASE_DIR / _data_env.lstrip("/")
elif Path(_data_env).is_absolute() and Path(_data_env).exists():
    DATA_DIR = Path(_data_env)
else:
    DATA_DIR = BASE_DIR / _data_env.lstrip("/")

FAERS_RAW_DIR = DATA_DIR / "faers_raw"
PATIENTS_DIR = DATA_DIR / "patients"
# Legacy invented-signal DB (quarantined, audit-02 P0-2). Nothing may
# construct FAERSDatabase(DB_PATH) without first checking the file exists:
# its __init__ creates the schema, which would resurrect the invented DB.
# Env-overridable so tests can point at an absent path.
_legacy_env = getenv_compat("LEGACY_FAERS_DB")
DB_PATH = Path(_legacy_env) if _legacy_env else DATA_DIR / "faers.db"

# Legacy demo auth gate (reaudit-02 P1-4). DEPLOY BLOCKER: demo accounts
# are public-by-design and any demo token can read any synthetic patient
# (IDOR by design for the local jury demo; scoping would break the
# clinician-demo cohort workflow/tests). Default stays enabled ONLY so
# the local demo + test suite keep working; any public deploy MUST set
# SAMEEKSHA_ENABLE_LEGACY_DEMO_AUTH=false (legacy LADIP_* name also
# honoured), which 503s login + all legacy patient/ingestion/simulate
# routes while the v2 demo stays up.
ENABLE_LEGACY_DEMO_AUTH = getenv_compat(
    "ENABLE_LEGACY_DEMO_AUTH", "true").lower() not in (
        "0", "false", "no", "off")

# Avishkaar v2 (Manikanta): DDInter store + engine version.
# Env-overridable so tests/deploys can point at a built DB without code edits.
_ddinter_env = getenv_compat("DDINTER_DB")
DDINTER_DB_PATH = Path(_ddinter_env) if _ddinter_env else DATA_DIR / "ddinter.db"
ENGINE_VERSION = getenv_compat("ENGINE_VERSION", "2.0.0-avishkaar")

# CORS allowlist (audit-02 P0-3): explicit origins only, never "*" with
# credentials. Comma-separated env override for the deployed web origin.
_DEFAULT_CORS_ORIGINS = (
    "http://localhost:3000,http://127.0.0.1:3000,"
    "http://localhost:8000,http://127.0.0.1:8000"
)
CORS_ALLOW_ORIGINS = [
    origin.strip()
    for origin in getenv_compat("CORS_ORIGINS", _DEFAULT_CORS_ORIGINS).split(",")
    if origin.strip() and origin.strip() != "*"
]

# Create directories if they don't exist
DATA_DIR.mkdir(parents=True, exist_ok=True)
FAERS_RAW_DIR.mkdir(parents=True, exist_ok=True)
PATIENTS_DIR.mkdir(parents=True, exist_ok=True)

# API Keys (env only; never commit real values)
OPENFDA_API_KEY = os.getenv("OPENFDA_API_KEY", "").strip()
# Legacy Gemini path disabled in v2: no PHI to external LLMs. Kept as an
# empty constant only so legacy imports do not break; the env var is
# deliberately NOT read.
GEMINI_API_KEY = ""

# Disproportionality / Evans' Criteria Thresholds (legacy signal table)
MIN_PRR_THRESHOLD = float(os.getenv("MIN_PRR_THRESHOLD", 2.0))
MIN_CHI2_THRESHOLD = float(os.getenv("MIN_CHI2_THRESHOLD", 4.0))
MIN_CASE_COUNT = int(os.getenv("MIN_CASE_COUNT", 3))

# NOTE: blind stable-duration suppression was removed in v2
# (EXECUTION.md #7); there is intentionally no suppression-months knob.

# Temporal Correlation Constants
ACUTE_ONSET_WINDOW_DAYS = 14  # Symptom onset within 14 days of drug start
DECHALLENGE_WINDOW_DAYS = 7   # Resolution within 7 days of drug cessation
RECHALLENGE_WEIGHT = 2        # Recurrence weight in causality

# Naranjo Probability Bins
NARANJO_DEFINITE_MIN = 9
NARANJO_PROBABLE_MIN = 5
NARANJO_POSSIBLE_MIN = 1

# OpenFDA base URL
OPENFDA_EVENT_URL = "https://api.fda.gov/drug/event.json"
RXNORM_BASE_URL = "https://rxnav.nlm.nih.gov/REST"
