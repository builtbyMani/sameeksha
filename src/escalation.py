"""Ward-hierarchy escalation draft (WP4): deterministic, printable,
non-directive clinician verification note.

Pure template rendering of an existing evaluation result — no I/O, no
LLM, no external calls, no patient-identifier fields, no timestamp
(same input -> byte-identical draft). Summaries describe findings only;
the action taken is the reviewing clinician's checkbox, never a command
from this module. Mechanism/action text from the engine is deliberately
NOT copied into the draft, so no directive wording can leak in.

Wording lock: this draft *supports NABH MOM.4.e documentation*; it never
claims the hospital/product is "NABH-compliant".
"""
from __future__ import annotations

import re
from typing import Any, Optional

DRAFT_TYPE = "NABH_MOM_4E_RECONCILIATION_DRAFT"
DRAFT_DISCLAIMER = (
    "DRAFT FOR CLINICIAN SIGN-OFF ONLY \u2014 Clinical decision support; "
    "does not replace physician judgment."
)
ACTION_TAKEN_OPTIONS = ["Held", "Modified", "Continued with Monitoring"]
TOPICAL_TIER = "TOPICAL_NOT_SYSTEMIC"


def _ascii(text: Any) -> str:
    """Ward-printable ASCII: fold dashes/quotes, drop anything else."""
    s = str(text if text is not None else "")
    for src, dst in (("\u2014", "-"), ("\u2013", "-"), ("\u2011", "-"),
                     ("\u2019", "'"), ("\u201c", '"'), ("\u201d", '"'),
                     ("\u00d7", "x"), ("\u2265", ">="), ("\u2264", "<=")):
        s = s.replace(src, dst)
    return " ".join(s.encode("ascii", "ignore").decode("ascii").split())


# Defense in depth (audit P0-2, extended audit #2, pre-merge audit
# P1-3): clinician-entered free text is echoed into the draft, so
# identifiers and directive phrases (including halt/cease/avoid and
# spaced-letter forms like "S T O P" / "s.t.o.p") are screened from
# every echoed string even for direct library use. The API rejects
# the same patterns with 422 in scanned candidates AND in free-text
# baseline/additions/drugs on the escalation endpoint, using
# contains_identifier()/contains_directive() below as the single
# source of truth (src/api_v2.py imports them; no mirrored copies).
# Word boundaries keep legitimate brands that merely contain a verb
# ("Stopain", "Starten") intact, and the PAN pattern cannot match
# the legitimate brand "Pan 40".
#
# Identifier categories (tokenized placeholders, never an echo):
# name (labelled/honorific), date of birth, PAN, Aadhaar, phone,
# email, labelled hospital ID. A bare two-word name with no label or
# co-occurring identifier is indistinguishable from a brand
# ("Volini Gel") and is not claimed to be caught; but when any
# identifier appears in an entry, the WHOLE entry is replaced by the
# placeholder(s), so a name typed beside a DOB/PAN/phone in the same
# free-text field (the reproduced audit case) never reaches the
# draft either.
_PHONE_LIKE = re.compile(r"\+?\d[\d\s\-()]{5,}\d|\d{7,}")
_EMAIL_LIKE = re.compile(r"\S*@\S*")
_ID_LABEL = re.compile(
    r"\b(?:uhid|mrn|patient\s*id|ip\s*no|op\s*no)"
    r"[\s:#.\-=]*[A-Za-z0-9][A-Za-z0-9\-/]*",
    re.IGNORECASE)
# PAN: 5 letters + 4 digits + 1 letter, optionally labelled. The
# label alone ("Pan 40") is a medicine, never a match.
_PAN_LIKE = re.compile(
    r"(?:\bpan\s*[:#.\-]?\s*)?\b[A-Za-z]{5}\d{4}[A-Za-z]\b")
# Aadhaar: 12 digits, grouped 4-4-4 or contiguous, optionally
# labelled. Checked before phone so it is tokenized as Aadhaar.
_AADHAAR_LIKE = re.compile(
    r"(?:\baadhaar\s*[:#.\-]?\s*)?"
    r"(?:\b\d{4}[\s\-]\d{4}[\s\-]\d{4}\b|\b\d{12}\b)",
    re.IGNORECASE)
# Date of birth: labelled or bare calendar date. The 2-4 digit year
# keeps dose frequencies ("1-0-1") from matching.
_DOB_LIKE = re.compile(
    r"(?:\b(?:dob|date\s+of\s+birth|birth\s*date)\s*[:#.\-]?\s*)?"
    r"(?:\b\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4}\b"
    r"|\b\d{4}[/\-]\d{1,2}[/\-]\d{1,2}\b"
    r"|\b\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|"
    r"nov|dec)[a-z]*\s+\d{4}\b)",
    re.IGNORECASE)
_DOB_LABEL = re.compile(r"\b(?:dob|date\s+of\s+birth|birth\s*date)\b",
                        re.IGNORECASE)
# Labelled / honorific name: "Patient Name: X Y", "Name: X Y",
# "Mr X Y", "patient X Y". Requires a capitalised name token after
# the label so ordinary prose ("patient judgment") never matches.
_NAME_LIKE = re.compile(
    r"\b(?i:patient\s*name|name\s*of\s+(?:the\s+)?patient|patient|"
    r"name|mr|mrs|ms|miss|master|s/o|w/o|d/o|h/o)"
    r"\s*[:.\-]?\s*[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,3}\b")
# Age/sex demographic fragment beside a name ("68M", "68 years old",
# "M/68"): identifier-adjacent, triggers whole-entry redaction.
_AGE_SEX_LIKE = re.compile(
    r"\b\d{1,3}\s*(?:years?|yrs?)\s*(?:old)?\s*[/,]?\s*[MF]\b"
    r"|\b[MF]\s*/\s*\d{1,3}\b|\b\d{1,3}\s*[MF]\b",
    re.IGNORECASE)

# Ordered: most specific first so placeholders are accurate.
_IDENTIFIER_PATTERNS = (
    ("aadhaar", _AADHAAR_LIKE),
    ("pan", _PAN_LIKE),
    ("dob", _DOB_LIKE),
    ("name", _NAME_LIKE),
    ("email", _EMAIL_LIKE),
    ("hospital-id", _ID_LABEL),
    ("age-sex", _AGE_SEX_LIKE),
)


def _phone_digits(text: str) -> bool:
    return any(sum(ch.isdigit() for ch in match.group()) >= 7
               for match in _PHONE_LIKE.finditer(text))


def identifier_categories(text: Any) -> list[str]:
    """Identifier categories present in free text, in pattern order.

    A bare DOB label with no parseable date still counts (the label
    itself announces identifier content). Phone is a >=7-digit run,
    matching the scanned-brand screening this replaces.
    """
    value = str(text or "")
    categories = [name for name, pattern in _IDENTIFIER_PATTERNS
                  if pattern.search(value)]
    if "dob" not in categories and _DOB_LABEL.search(value):
        categories.append("dob")
    if _phone_digits(value) and "aadhaar" not in categories:
        categories.append("phone")
    return categories


def contains_identifier(text: Any) -> bool:
    return bool(identifier_categories(text))


_SPACED_DIRECTIVE = "|".join(
    r"[\s.\-_]+".join(word)
    for word in ("stop", "start", "halt", "cease", "avoid",
                 "discontinue"))
_DIRECTIVE = re.compile(
    r"(?:\b(?:stop|start|halt|cease|avoid|discontinue|discontinued|"
    r"do\s+not\s+take|never\s+take|"
    r"all\s+(?:medicines|medications|meds))\b"
    r"|(?<![A-Za-z])(?:" + _SPACED_DIRECTIVE + r")(?![A-Za-z]))"
    r"(?:\s+(?:all|the|now|immediately|medicines|medications|meds))*",
    re.IGNORECASE)


def contains_directive(text: Any) -> bool:
    return bool(_DIRECTIVE.search(str(text or "")))


def _redact(text: str) -> str:
    """Tokenized placeholders; identifiers redact the whole entry.

    Whole-entry (not span) redaction is deliberate: a name typed
    beside a DOB/PAN/phone/Aadhaar in one free-text field must not
    survive just because the name itself matched no pattern. The
    placeholder names only the category, never any part of the
    submitted value. Directive phrases keep span redaction so a
    legitimate medicine name beside one remains readable.
    """
    categories = identifier_categories(text)
    if categories:
        return " ".join(f"[redacted-{category}]"
                        for category in categories)
    return _DIRECTIVE.sub("[redacted-directive]", text)


def _echo(text: Any) -> str:
    """ASCII-fold + redact a clinician-entered string before echo."""
    return _redact(_ascii(text))


def _level(item: dict[str, Any]) -> str:
    return str(item.get("severity") or item.get("level") or "").strip().lower()


def _involved_salts(card: dict[str, Any]) -> list[str]:
    """Salts/pair for a card, in evaluation order, de-duplicated."""
    salts: list[str] = []

    def add(name: Any) -> None:
        name = _echo(name)
        if name and name not in salts:
            salts.append(name)

    for name in card.get("salts") or []:
        add(name)
    if card.get("salt"):
        add(card["salt"])
    for name in card.get("pair") or []:
        add(name)
    for sub in card.get("sub_alerts") or []:
        if isinstance(sub, dict):
            for name in sub.get("pair") or []:
                add(name)
            for name in sub.get("salts") or []:
                add(name)
            if sub.get("salt"):
                add(sub["salt"])
    return salts


def _card_line(card: dict[str, Any], kind: str) -> str:
    title = _echo(card.get("title") or card.get("headline")
                   or card.get("syndrome") or card.get("id") or kind)
    syndrome = _echo(card.get("syndrome") or card.get("id") or kind)
    salts = _involved_salts(card)
    parts = [f"[{_level(card).upper()}] {title} ({syndrome})"]
    if salts:
        parts.append("involved salts: " + " + ".join(salts))
    if kind == "duplication":
        sources = []
        for src in card.get("sources") or []:
            brand = _echo(src.get("brand") or src.get("input")
                          if isinstance(src, dict) else src)
            if brand and brand not in sources:
                sources.append(brand)
        if sources:
            parts.append("sources: " + ", ".join(sources))
    parts.append(f"level: {_level(card)}")
    return " - ".join(parts)


def _action_items(evaluation: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """(kind, item) in evaluation order, de-duplicated across layers.

    The engine also emits aggregate grouped cards for lab drift and
    duplication; when the individual lab/duplication alerts are present
    those are listed instead of the aggregate, so one finding is never
    counted twice. Fallback results (no aggregate cards) list their
    lab/duplication alerts directly.
    """
    grouped = [c for c in evaluation.get("grouped_cards") or []
               if isinstance(c, dict)]
    lab = [c for c in evaluation.get("lab_alerts") or [] if isinstance(c, dict)]
    dup = [c for c in evaluation.get("duplication_alerts") or []
           if isinstance(c, dict)]
    items: list[tuple[str, dict[str, Any]]] = []
    for card in grouped:
        syndrome = str(card.get("syndrome") or "")
        if syndrome == "lab_drift" and lab:
            continue  # individual lab alerts below carry the detail
        if syndrome == "duplication" and dup:
            continue  # individual duplication alerts below carry sources
        items.append(("grouped", card))
    items.extend(("lab", card) for card in lab)
    items.extend(("duplication", card) for card in dup)
    return items


def _unassessed_label(entry: Any) -> Optional[str]:
    if isinstance(entry, str):
        return _echo(entry) or None
    if not isinstance(entry, dict):
        return None
    if entry.get("input"):
        return _echo(entry["input"])
    pairs = entry.get("pairs") or []
    count = entry.get("pair_count") or len(pairs)
    kind = _ascii(entry.get("type") or "unassessed").replace("_", " ")
    if pairs and isinstance(pairs[0], (list, tuple)):
        first = " + ".join(_echo(p) for p in pairs[0])
        return f"{kind}: {first} ({count} pair(s) unassessed)"
    return f"{kind} ({count} item(s) unassessed)" if count else kind


def _is_topical(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    for key in ("tier", "status", "banner", "decision"):
        if TOPICAL_TIER in str(entry.get(key) or "").upper():
            return True
    classes = entry.get("classes") or []
    return any(TOPICAL_TIER in str(c).upper() or str(c).lower() == "topical"
               for c in classes)


def _brand_of(entry: dict[str, Any]) -> str:
    return _echo(entry.get("brand") or entry.get("input")
                 or entry.get("name") or entry.get("inn") or "")


def build_escalation_draft(
    evaluation: dict[str, Any],
    *,
    baseline: list[str],
    additions: list[str],
    scanned: Optional[list[dict]] = None,
) -> dict[str, Any]:
    """Build the sign-off draft from an evaluation result dict.

    ``scanned`` is the pharmacist's outside-strip intake record
    ([{brand, tier}]); scanned items are recorded, not re-evaluated —
    confirmed additions belong in ``additions``. Without ``scanned``,
    additions are listed as the outside strips with a derived tier.
    """
    evaluation = evaluation if isinstance(evaluation, dict) else {}
    baseline = [_echo(b) for b in baseline or [] if _echo(b)]
    additions = [_echo(a) for a in additions or [] if _echo(a)]

    unassessed_items: list[str] = []
    for entry in evaluation.get("unassessed") or []:
        label = _unassessed_label(entry)
        if label and label not in unassessed_items:
            unassessed_items.append(label)
    unassessed_inputs = {
        _echo(e.get("input")).lower()
        for e in evaluation.get("unassessed") or []
        if isinstance(e, dict) and e.get("input")
    }

    topical_exclusions: list[str] = []

    def add_topical(brand: str) -> None:
        if brand and brand not in topical_exclusions:
            topical_exclusions.append(brand)

    # Topical flags already present in the evaluation (salts/candidates).
    for key in ("salts", "candidates", "unassessed"):
        for entry in evaluation.get(key) or []:
            if _is_topical(entry):
                add_topical(_brand_of(entry))

    if scanned is not None:
        scanned_strips = []
        for entry in scanned:
            if not isinstance(entry, dict):
                continue
            brand = _brand_of(entry)
            tier = _ascii(entry.get("tier") or entry.get("status") or "")
            if not brand:
                continue
            scanned_strips.append({"brand": brand, "tier": tier})
            if _is_topical(entry):
                add_topical(brand)
            if tier.upper() == "UNASSESSED" and brand not in unassessed_items:
                unassessed_items.append(brand)
    else:
        scanned_strips = []
        for brand in additions:
            if brand in topical_exclusions:
                tier = TOPICAL_TIER
            elif brand.lower() in unassessed_inputs:
                tier = "UNASSESSED"
            else:
                tier = "confirmed_addition"
            scanned_strips.append({"brand": brand, "tier": tier})

    items = _action_items(evaluation)
    major_summary = [_card_line(card, kind) for kind, card in items
                     if _level(card) == "major"]
    moderate_count = sum(1 for _kind, card in items
                         if _level(card) == "moderate")
    collapsed = [c for c in evaluation.get("collapsed_baseline") or []
                 if isinstance(c, dict)]
    not_collapsed = [c for c in
                     evaluation.get("baseline_alerts_not_collapsed") or []
                     if isinstance(c, dict)]
    counts = {
        "major_cards": len(major_summary),
        "moderate_cards": moderate_count,
        "collapsed_baseline": len(collapsed),
        "baseline_alerts_not_collapsed": len(not_collapsed),
        "unassessed": len(unassessed_items),
    }

    # Lab freshness (audit P1-1): a stale / not-assessed freshness
    # state must be prominent in the draft, never hidden behind a
    # "(no major cards)" clean sheet.
    raw_freshness = evaluation.get("lab_freshness")
    if isinstance(raw_freshness, dict) and raw_freshness.get("status"):
        lab_freshness = {
            "status": _ascii(raw_freshness.get("status")),
            "lab_age_days": raw_freshness.get("lab_age_days"),
            "threshold_days": raw_freshness.get("threshold_days"),
            "affected_salts": [_echo(x) for x in
                               raw_freshness.get("affected_salts") or []
                               if _echo(x)],
            "message": _echo(raw_freshness.get("message") or ""),
        }
    else:
        lab_freshness = {
            "status": "LAB_FRESHNESS_NOT_ASSESSED",
            "lab_age_days": None, "threshold_days": None,
            "affected_salts": [],
            "message": "Lab freshness was not assessed in this "
                       "evaluation; no freshness clearance is claimed.",
        }
    freshness_status = lab_freshness["status"].upper()
    freshness_lines: list[str] = []
    if freshness_status != "LAB_FRESH":
        if "STALE" in freshness_status:
            heading = "LAB FRESHNESS - STALE, RECHECK REQUIRED"
        else:
            heading = "LAB FRESHNESS - NOT ASSESSED"
        age = lab_freshness["lab_age_days"]
        affected = ", ".join(lab_freshness["affected_salts"]) or "none listed"
        freshness_lines = [
            "",
            heading,
            f"  Status: {freshness_status}"
            + (f"; lab age {age} day(s)" if age is not None else "")
            + f"; affected salt(s): {affected}.",
        ]
        if lab_freshness["message"]:
            freshness_lines.append(f"  {lab_freshness['message']}")
        freshness_lines.append(
            "  Baseline safety clearance is not claimed on stale or "
            "unassessed labs; fresh labs require clinician review.")

    intake = {
        "confirmed_baseline_meds": baseline,
        "scanned_outside_strips": scanned_strips,
        "topical_exclusions": topical_exclusions,
        "unassessed_items": unassessed_items,
    }
    signoff = {
        "reviewing_physician_name_reg_no": "",
        "action_taken_options": list(ACTION_TAKEN_OPTIONS),
        "action_taken": None,
        "timestamp_signature": "",
    }

    lines = [
        DRAFT_DISCLAIMER,
        "",
        "MEDICATION RECONCILIATION - CLINICIAN VERIFICATION NOTE",
        "Supports NABH MOM.4.e documentation. Synthetic demo case; "
        "identifiers must not be entered; enter clinician-entered "
        "medicine names only - draft echoes clinician-entered names "
        "as typed, verify before sign-off. Identifier-shaped entries "
        "(name label, DOB, PAN, Aadhaar, phone, hospital ID) are "
        "rejected by the API and redacted to tokenized placeholders "
        "in this draft; a bare name with no identifier cannot be "
        "distinguished from a brand name.",
        "",
        "PHARMACIST INTAKE SUMMARY",
        "Confirmed baseline medicines:",
    ]
    lines += [f"  - {med}" for med in baseline] or ["  - (none recorded)"]
    lines.append("Scanned outside strips:")
    lines += [f"  - {s['brand']} (tier: {s['tier'] or 'not recorded'})"
              for s in scanned_strips] or ["  - (none recorded)"]
    lines.append("Topical exclusions (non-systemic, not interaction-checked):")
    lines += [f"  - {brand}" for brand in topical_exclusions] \
        or ["  - (none)"]
    lines.append("Unassessed items (not in database; clinician judgment "
                 "required, not evidence of safety):")
    lines += [f"  - {item}" for item in unassessed_items] or ["  - (none)"]
    lines += freshness_lines
    lines += ["", "MAJOR ACTION CARDS FOR CLINICIAN REVIEW"]
    lines += [f"  {i}. {line}" for i, line in enumerate(major_summary, 1)] \
        or ["  (no major cards in this evaluation)"]
    lines += [
        "",
        f"Counts: major cards {counts['major_cards']}, moderate cards "
        f"{counts['moderate_cards']} (not listed above), collapsed "
        f"reviewed-baseline pairs {counts['collapsed_baseline']}, "
        f"baseline alerts not collapsed "
        f"{counts['baseline_alerts_not_collapsed']}, "
        f"unassessed items {counts['unassessed']}. "
        f"Lab freshness: {freshness_status}.",
        "",
        "RMO / TREATING DOCTOR SIGN-OFF",
        "Reviewing Physician Name / Reg No.: ______________________________",
        "Action Taken: " + "  ".join(f"[ ] {opt}"
                                      for opt in ACTION_TAKEN_OPTIONS),
        "Timestamp / Signature: ______________________________",
        "",
        DRAFT_DISCLAIMER,
    ]

    return {
        "draft_type": DRAFT_TYPE,
        "disclaimer": DRAFT_DISCLAIMER,
        "pharmacist_intake_summary": intake,
        "major_action_cards_summary": major_summary,
        "lab_freshness": lab_freshness,
        "counts": counts,
        "rmo_signoff_block": signoff,
        "plain_text": "\n".join(lines),
        "generated_from": {
            "source": "deterministic_template",
            "external_calls": "none",
            "synthetic_only": True,
        },
    }
