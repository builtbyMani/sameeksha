"""Segregated FastAPI Backend Package for LADIP.

Keep package import side-effect free so ``backend.v2_app`` can run in a slim
v2 environment without legacy ``src.api`` dependencies (pymupdf, etc.).
"""

__all__ = ["app"]


def __getattr__(name: str):
    if name == "app":
        from src.api import app
        return app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
