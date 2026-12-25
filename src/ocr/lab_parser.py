"""Deterministic printed lab-slip parser for Sameeksha (WP2 peak build).

Pure regex + plausibility-range validation over OCR lines already
extracted by the existing RapidOCR path (``src.ocr.engine``). No I/O,
no second OCR model, no external calls, no LLM.

Safety contract:
  * Label-anchored only: a number is captured only when it directly
    follows a recognised lab label (``eGFR``, ``Potassium (K+)``,
    ``S. Creatinine``, ``PT-INR``, ``HbA1c`` ...), with nothing but
    separators, a parenthetical alias/unit/reference-range, filler
    words (``level is``) or a unit in between. Age/weight/phone
    numbers elsewhere on the slip can never be captured.
  * Plausibility gate: a matched value outside the lab's physiological
    range is rejected (``null`` + warning), never clamped or
    decimal-shifted — this is the guard against OCR decimal-drop
    reads such as ``K+ 45`` for ``4.2``. A censored read (``eGFR
    >60``) is likewise rejected: a limit is not a value.
  * Reference ranges: the result is the first number after the label,
    so ``Potassium 5.4 (3.5 - 5.1)`` yields ``5.4``; a parenthetical
    range/unit before the result (``eGFR (mL/min/1.73m2) 26``) is
    skipped, never read as the value.
  * Lookalike guards: ``Creatinine Clearance`` / urine creatinine /
    creatine-kinase style lines never fill serum creatinine;
    ``Vitamin K`` never fills potassium (``K+`` only); ``INR`` must
    be a standalone token (never inside another word, never a bill
    amount); ``PT 14.2 sec`` (prothrombin seconds) never fills INR;
    a ratio (``Potassium/Sodium ...``) never fills potassium.
  * Duplicates: the first plausible value in document order wins. A
    later identical value is a silent duplicate; a later conflicting
    plausible value keeps the first and adds a warning.
  * Zero-PHI output: only a ``raw_snippet`` of <= 40 chars anchored at
    the lab label and ending at the value (plus its unit) is returned
    — never the full line, never preceding name/phone/UHID text.
    Warnings name only the lab and the rejected lab value.
  * Nothing here mutates clinical state: callers must surface the
    result behind ``requires_clinician_confirm: true``.
"""
from __future__ import annotations

import math
import re
from typing import Any, Optional

# lab key -> (unit, plausible low, plausible high). INR has no unit.
LAB_SPECS: dict[str, tuple[Optional[str], float, float]] = {
    "egfr": ("mL/min/1.73m2", 2.0, 180.0),
    "creatinine": ("mg/dL", 0.2, 20.0),
    "potassium": ("mEq/L", 1.5, 9.5),
    "inr": (None, 0.5, 15.0),
    "hba1c": ("%", 3.0, 20.0),
}

MAX_LINES = 500
MAX_LINE_CHARS = 500
MAX_SNIPPET_CHARS = 40
# The result number must start within this many chars after the label
# ends; beyond that it belongs to some other column/field.
MAX_LABEL_VALUE_GAP = 40

_LABEL_PATTERNS: dict[str, "re.Pattern[str]"] = {
    "egfr": re.compile(
        r"(?<![A-Za-z])(?:estimated\s+(?:glomerular\s+filtration\s+rate|gfr)"
        r"|e[-\s]?gfr|gfr)(?![A-Za-z])",
        re.IGNORECASE),
    "creatinine": re.compile(
        r"(?<![A-Za-z])(?:serum\s+|s\.\s*)?creatinine(?![A-Za-z])",
        re.IGNORECASE),
    "potassium": re.compile(
        r"(?<![A-Za-z])(?:(?:serum\s+|s\.\s*)?potassium"
        r"(?:\s*\(\s*k\+\s*\))?|(?:serum\s+|s\.\s*)?k\+)(?![A-Za-z])",
        re.IGNORECASE),
    "inr": re.compile(
        r"(?<![A-Za-z])(?:pt\s*[-/]\s*inr|inr)(?![A-Za-z])",
        re.IGNORECASE),
    "hba1c": re.compile(
        r"(?<![A-Za-z0-9])(?:hb\s?a1c"
        r"|(?:glycated|glycosylated)\s+(?:haemoglobin|hemoglobin)"
        r"|(?:haemoglobin|hemoglobin)\s+a1c)(?![A-Za-z0-9])",
        re.IGNORECASE),
}

# Words allowed between a label and its result value. Anything else
# alphabetic (``eGFR category G3a``) breaks the anchor: no capture.
_FILLER_WORDS = {
    "result", "value", "level", "levels", "is", "was", "reported",
    "serum", "plasma", "blood", "concentration", "ngsp", "ifcc",
    "k+", "inr", "pt",
}
# Unit tokens allowed between label and value (rare column order) and
# recognised immediately after the value for the snippet.
_UNIT_RE = re.compile(
    r"(?:ml\s*/\s*min(?:\s*/\s*1\.73\s*m\s*(?:2|²))?"
    r"|mg\s*/\s*dl|meq\s*/\s*l|mmol\s*/\s*l|g\s*/\s*dl|µmol\s*/\s*l"
    r"|umol\s*/\s*l|percent|%)",
    re.IGNORECASE)
# Thousands-grouped first (``1,800`` is 1800, not 1.800), then a plain
# decimal, then a decimal comma with 1-2 digits (``5,4`` -> 5.4).
_NUMBER_RE = re.compile(
    r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+,\d{1,2}(?!\d)|\d+(?:\.\d+)?")
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z+]*")
_SEPARATORS = " \t:=|;,"
# A bare next line that is only a number (+ unit): column-split OCR
# where the label line carries no value (``Potassium`` / ``5.4 mEq/L``).
_BARE_VALUE_LINE_RE = re.compile(
    r"^\s*(?P<value>\d+,\d{1,2}(?!\d)|\d+(?:\.\d+)?)"
    r"\s*(?:ml\s*/\s*min(?:\s*/\s*1\.73\s*m\s*(?:2|²))?|mg\s*/\s*dl"
    r"|meq\s*/\s*l|mmol\s*/\s*l|%)?\s*$",
    re.IGNORECASE)
_BILLING_WORDS = ("amount", "total", "bill", "charges", "price", "fee")
# "Ref Range Potassium 3.5 - 5.1": the range label precedes the lab
# label, so the first number is the range bound, not a result.
_REF_RANGE_LABEL_RE = re.compile(
    r"\b(?:ref(?:erence)?\.?\s*(?:range|interval|values?)"
    r"|normal\s+(?:range|values?))\b", re.IGNORECASE)
# "Potassium 5 .4": OCR split the decimal; reading 5.0 would be a
# false-normal. Reject + warn instead of guessing the join.
_SPACED_DECIMAL_RE = re.compile(r"^\s+\.\s*\d|^\s*\.\s+\d")
# "Potassium 3.5 - 5.1" with no unit/result marker: a range, not a
# result. (Result-then-range "5.4 (3.5 - 5.1)" / "5.4 mEq/L - ..."
# does not match: parenthesis/unit intervenes.)
_RANGE_TAIL_RE = re.compile(r"^\s*[-\u2013\u2014]\s*\d")


def _parse_number(token: str) -> float:
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", token):
        return float(token.replace(",", ""))
    return float(token.replace(",", "."))


def _fmt(value: float) -> str:
    return f"{value:g}"


def _confidence(line: Any) -> Optional[float]:
    if not isinstance(line, dict):
        return None
    conf = line.get("confidence", line.get("score"))
    if (isinstance(conf, (int, float)) and not isinstance(conf, bool)
            and math.isfinite(conf) and 0.0 <= conf <= 1.0):
        return round(float(conf), 4)
    # Out-of-range confidence is not a probability: null, never
    # clamped into a plausible-looking value.
    return None


def _normalise_input(lines: Any) -> list[tuple[str, Optional[float]]]:
    if lines is None:
        return []
    if isinstance(lines, str):
        lines = lines.splitlines()
    if not isinstance(lines, (list, tuple)):
        return []
    out: list[tuple[str, Optional[float]]] = []
    for item in lines[:MAX_LINES]:
        if isinstance(item, str):
            text, conf = item, None
        elif isinstance(item, dict):
            raw = item.get("text") or item.get("line") or ""
            text = raw if isinstance(raw, str) else ""
            conf = _confidence(item)
        else:
            continue
        text = text.strip()[:MAX_LINE_CHARS]
        if text:
            out.append((text, conf))
    return out


def _guarded_out(lab: str, text: str, match: "re.Match[str]") -> bool:
    """Lookalike lines that must never fill ``lab``."""
    before = text[:match.start()].lower()
    after = text[match.end():].lstrip()
    if after.startswith("/"):
        return True  # ratio, e.g. Potassium/Sodium, Creatinine/Albumin
    if lab == "creatinine":
        if re.match(r"(?:clearance|kinase|phosphokinase)\b", after,
                    re.IGNORECASE):
            return True
        if re.search(r"\burine\s*$", before):
            return True
    elif lab == "potassium":
        if re.search(r"\bvitamin\s*$", before):
            return True
    elif lab == "inr":
        if any(re.search(rf"\b{word}\b", before)
               for word in _BILLING_WORDS):
            return True
    return False


def _value_after(text: str, pos: int):
    """First result number anchored after a label ending at ``pos``.

    Returns ``(value, value_start, value_end, censored)`` or ``None``
    when no number is anchored to the label. Parenthetical aliases,
    units and reference ranges before the result are skipped; any
    other alphabetic word breaks the anchor.
    """
    i = pos
    limit = min(len(text), pos + MAX_LABEL_VALUE_GAP)
    while i < limit:
        char = text[i]
        if char in _SEPARATORS or char == "-":
            i += 1
            continue
        if char == "(":
            close = text.find(")", i, limit + 20)
            if close == -1:
                return None
            inner = text[i + 1:close].strip()
            number = _NUMBER_RE.fullmatch(inner)
            if number:  # value itself parenthesised: ``Potassium (5.4)``
                return (_parse_number(inner), i + 1, close + 1, False)
            i = close + 1  # alias / unit / reference range: skip it
            continue
        if char in "<>≤≥":
            j = i + 1
            while j < limit and text[j] == " ":
                j += 1
            number = _NUMBER_RE.match(text, j)
            if number:
                return (_parse_number(number.group()), j,
                        number.end(), True)
            return None
        number = _NUMBER_RE.match(text, i)
        if number:
            return (_parse_number(number.group()), i, number.end(), False)
        unit = _UNIT_RE.match(text, i)
        if unit:
            i = unit.end()
            continue
        word = _WORD_RE.match(text, i)
        if word and word.group().lower() in _FILLER_WORDS:
            i = word.end()
            continue
        return None
    return None


def _snippet(text: str, label_start: int, value_end: int,
             label_text: str, value_text: str) -> str:
    end = value_end
    tail = text[value_end:value_end + 16]
    unit = re.match(r"\s*(?:ml\s*/\s*min|mg\s*/\s*dl|meq\s*/\s*l"
                    r"|mmol\s*/\s*l|%)", tail, re.IGNORECASE)
    if unit:
        end = value_end + unit.end()
    snippet = re.sub(r"\s+", " ", text[label_start:end]).strip()
    if len(snippet) > MAX_SNIPPET_CHARS:
        snippet = re.sub(r"\s+", " ",
                         f"{label_text} {value_text}").strip()
    return snippet[:MAX_SNIPPET_CHARS]


def parse_lab_lines(lines: Any) -> dict:
    """Extract eGFR/creatinine/potassium/INR/HbA1c from OCR lines.

    ``lines`` is a list of ``{text, confidence}`` dicts (the
    ``_normalise_lines`` shape) or plain strings. Returns
    ``{"extracted_labs": {lab: {value, unit, raw_snippet,
    confidence} | None}, "warnings": [...]}`` with every lab key
    always present. Pure and deterministic; no I/O.
    """
    extracted: dict[str, Optional[dict]] = {lab: None for lab in LAB_SPECS}
    warnings: list[str] = []

    def warn(message: str) -> None:
        if message not in warnings:
            warnings.append(message)

    normalised = _normalise_input(lines)
    for index, (text, conf) in enumerate(normalised):
        # All label matches on the line, in document order; overlapping
        # matches (longest label wins) are resolved before parsing.
        matches = []
        for lab, pattern in _LABEL_PATTERNS.items():
            for match in pattern.finditer(text):
                matches.append((match.start(), -(match.end() - match.start()),
                                lab, match))
        matches.sort(key=lambda item: (item[0], item[1]))
        occupied_until = -1
        for start, _neg_len, lab, match in matches:
            if start < occupied_until:
                continue
            occupied_until = match.end()
            if _REF_RANGE_LABEL_RE.search(text[:match.start()]):
                warn(f"{lab} reference-range line skipped - no result "
                     "captured, confirm manually")
                continue
            if _guarded_out(lab, text, match):
                continue
            found = _value_after(text, match.end())
            value_conf = conf
            snippet = None
            if found is None:
                # Column-split OCR: label alone on this line, bare
                # number (+ unit) alone on the next. The next line is
                # pure number/unit, so no PHI can ride along.
                remainder = text[match.end():].strip(" \t:=|;,-")
                bare = None
                if not remainder and index + 1 < len(normalised):
                    bare = _BARE_VALUE_LINE_RE.match(normalised[index + 1][0])
                if bare is None:
                    continue
                value = _parse_number(bare.group("value"))
                censored = False
                value_conf = normalised[index + 1][1]
                if value_conf is None:
                    value_conf = conf
                snippet = _snippet(
                    f"{match.group()} {bare.group('value')}", 0,
                    len(match.group()) + 1 + len(bare.group("value")),
                    match.group(), bare.group("value"))
            else:
                value, value_start, value_end, censored = found
                snippet = _snippet(text, match.start(), value_end,
                                   match.group(),
                                   text[value_start:value_end])
            if found is not None:
                tail = text[value_end:]
                token = text[value_start:value_end]
                if "." not in token and "," not in token \
                        and _SPACED_DECIMAL_RE.match(tail):
                    warn(f"{lab} value has a spaced decimal point - "
                         "rejected, confirm manually")
                    continue
                if _RANGE_TAIL_RE.match(tail):
                    warn(f"{lab} line looks like a reference range, "
                         "not a result - rejected, confirm manually")
                    continue
            unit, low, high = LAB_SPECS[lab]
            if censored:
                warn(f"{lab} reported as a limit ({_fmt(value)}) — "
                     "rejected, confirm manually")
                continue
            if not low <= value <= high:
                warn(f"{lab} value {_fmt(value)} outside plausible "
                     "range — rejected, confirm manually")
                continue
            existing = extracted[lab]
            if existing is None:
                extracted[lab] = {
                    "value": value,
                    "unit": unit,
                    "raw_snippet": snippet,
                    "confidence": value_conf,
                }
            elif existing["value"] != value:
                warn(f"multiple {lab} values found "
                     f"({_fmt(existing['value'])} and {_fmt(value)}) — "
                     "first kept, confirm manually")
            # Identical duplicate (eGFR + GFR lines): silent.
    return {"extracted_labs": extracted, "warnings": warnings}
