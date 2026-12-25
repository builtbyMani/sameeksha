"""Fresh-install regression tests for runtime-only dependencies.

The Windows hall failure on 24 Dec 2026 was caused by httpx living only
in requirements-dev.txt while src/voice/providers.py imports it at
runtime. The defensive router mount swallowed the ImportError and every
/demo/voice-* route returned 404.
"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _requirement_names(path: Path) -> set[str]:
    names = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        name = line
        for separator in ("<", ">", "=", "!", "~", "[", ";", " "):
            name = name.split(separator, 1)[0]
        names.add(name.strip().lower().replace("_", "-"))
    return names


def test_voice_runtime_dependency_is_not_dev_only():
    runtime = _requirement_names(ROOT / "requirements.txt")
    assert "httpx" in runtime


def test_optional_router_mount_failures_are_logged():
    source = (ROOT / "src" / "api_v2.py").read_text(encoding="utf-8")
    assert "OCR router failed to mount" in source
    assert "Voice router failed to mount" in source
    assert "logger.exception" in source
