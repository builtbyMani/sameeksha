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


def test_discharge_pdf_runtime_dependency_is_not_dev_only():
    # src/ocr/pdf_parser.py imports pypdf at runtime (lazily, so a
    # missing install degrades to 503 PDF_PARSER_UNAVAILABLE instead
    # of breaking boot) — it must still ship in requirements.txt.
    runtime = _requirement_names(ROOT / "requirements.txt")
    assert "pypdf" in runtime


def _pypdf_pins(path: Path) -> list[str]:
    pins = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line.lower().startswith("pypdf"):
            pins.append(line)
    return pins


def test_pypdf_pinned_once_identically_in_both_requirement_files():
    # Pre-merge audit P0/P2: the slim Windows install
    # (requirements-v2.txt) omitted pypdf entirely, and the old
    # >=4.0,<7.0 span was untested at the edges. Both files now
    # carry exactly one identical pin on the tested 6.21 line
    # (tested at 6.21.4; decompression caps use its
    # apply_configuration limits).
    full = _pypdf_pins(ROOT / "requirements.txt")
    slim = _pypdf_pins(ROOT / "requirements-v2.txt")
    assert len(full) == 1, full
    assert slim == full, (slim, full)
    assert full[0].startswith("pypdf>=6.21"), full
    assert "<7" in full[0], full
    # The slim v2 file is the demo-laptop install: voice httpx and
    # OCR deps must be there too, legacy AGPL pymupdf must not.
    v2 = _requirement_names(ROOT / "requirements-v2.txt")
    assert {"httpx", "pypdf", "rapidocr-onnxruntime"} <= v2
    assert "pymupdf" not in v2


def test_optional_router_mount_failures_are_logged():
    source = (ROOT / "src" / "api_v2.py").read_text(encoding="utf-8")
    assert "OCR router failed to mount" in source
    assert "Voice router failed to mount" in source
    assert "logger.exception" in source
