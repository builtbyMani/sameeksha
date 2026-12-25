"""Sameeksha OCR: raw text extraction from medicine strip/box photos.

Public surface is :func:`extract_text`. It returns raw OCR lines only —
brand/salt interpretation lives in the matching layer, and unknown or
unreadable input yields empty lines plus a status, never invented text.
"""
from .engine import ENGINE_NAME, extract_text
from .preprocess import ImageValidationError, decode_image

__all__ = ["ENGINE_NAME", "ImageValidationError", "decode_image", "extract_text"]
