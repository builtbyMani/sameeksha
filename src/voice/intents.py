"""Deterministic voice intent router (no LLM, no external calls).

answer_query() is a pure function over structured inputs: transcript,
language, regimen (with schedule fields), last_scan (OCR state) and
evaluation (engine grouped cards / lab alerts / unassessed). Spoken text is
rendered only from locked templates + structured card fields; mechanism
wording is quoted from card fields, never invented.

Priority: stop/change guard > symptom guard > CHECK_SCANNED_SAFETY >
REGIMEN_SCHEDULE > LIST_CURRENT_MEDS > LAB_DRIFT_STATUS > OUT_OF_SCOPE_GUARD.
"""
from __future__ import annotations

import re
import unicodedata

from .templates import localise_schedule_field, normalise_language, render

INTENTS = (
    "CHECK_SCANNED_SAFETY", "REGIMEN_SCHEDULE", "LIST_CURRENT_MEDS",
    "LAB_DRIFT_STATUS", "OUT_OF_SCOPE_GUARD",
)

# Demo brands + common salts for mention matching (regimen brands added live).
KNOWN_BRANDS = [
    "Telma-H 80", "Telma-H 40", "Telma-H", "Glycomet-GP 1", "Glycomet-GP",
    "Atorva 20", "Ecosprin-AV 75", "Ecosprin-AV", "Ecosprin 75",
    "Zerodol-SP", "Zerodol-P", "Zerodol", "Combiflam", "Dolo-650", "Dolo 650",
    "Voveran", "Meftal-Spas", "Shelcal-500", "Acitrom", "Volini Gel",
    "Volini", "Crocin", "Allegra", "Pantop", "Digene", "Saridon", "Disprin",
]
KNOWN_SALTS = [
    "telmisartan", "hydrochlorothiazide", "glimepiride", "metformin",
    "atorvastatin", "aspirin", "aceclofenac", "paracetamol", "ibuprofen",
    "diclofenac", "acenocoumarol", "mefenamic acid", "dicyclomine",
    "serratiopeptidase", "calcium carbonate", "cholecalciferol",
]

_STOP_PATTERNS = [
    r"\bstop\b", r"\bdiscontinue\b", r"\bquit\b", r"\bskip\b.*\b(dose|medicine|tablet)\b",
    r"\bchange\b.*\b(medicine|dose|tablet|drug)\b", r"\b(reduce|increase|double|halve)\b.*\b(dose|medicine)\b",
    r"\bshould i (stop|change|skip|reduce|increase)\b",
    "ఆపవచ్చా", "ఆపేయ", "మానేయ", "మార్చవచ్చా",
    r"\baapavacha\b", r"\baapey", r"\bmaaney", r"\bmaarchavacha\b",
    r"\btablet aap", r"\bmandhu aap", r"\bmandu aap",
    # Transliterated Telugu double/stop/increase-dose (reaudit-01 P1-3)
    r"\brendu retlu\b", r"\brendu rethlu\b", r"\bdouble (veyyala|veseyala|veskovacha|dose)\b",
    r"\baapeyala\b", r"\baapeyyaala\b", r"\baapeyyala\b",
    r"\bdose (penchala|penchavacha|ekkuva veyyala)\b",
    # Hindi transliteration stop/change/increase
    r"\bband kar", r"\bbandh kar", r"\bdawai band\b", r"\bdawa band\b",
    r"\bdose badha", r"\bdose badhana\b", r"\bdose kam kar", r"\bdose double\b",
    r"\bdouble dose\b.*\b(kar|le|lu|du)\b",
]

_EMERGENCY_PATTERNS = [
    r"\bchest pain\b", r"\bbleeding\b", r"\bhaemorrhage\b", r"\bhemorrhage\b",
    r"\bbreathless", r"\b(shortness of breath|difficulty breathing|cannot breathe|can't breathe)\b",
    r"\bfaint", r"\bpassed out\b", r"\bseizure\b", r"\bconvulsion",
    r"\bswelling (of )?(lips|tongue|face|throat)\b", r"\blips? swelling\b",
    r"\bunconscious\b", r"\bheart attack\b", r"\bstroke\b",
    "ఛాతీ నొప్పి", "రక్తస్రావం", "శ్వాస తీసుకోలే", "ఊపిరి ఆడటం లేదు",
    "స్పృహ కోల్పో", "మూర్ఛ", "పెదవులు వాచి", "నాలుక వాచి",
    r"\bchati noppi\b", r"\bchest noppi\b", r"\braktasraavam\b",
    r"\boopiri aadadam ledu\b", r"\bspriha kolpo", r"\bmoorcha\b",
    # Telugu transliteration variants (reaudit-01 P1-1)
    r"\boopiri (aadadam|aadatam|aadadam) ledu\b", r"\boopiri raavatam ledu\b",
    r"\boopiri andadam ledu\b", r"\braktham\b", r"\braktam (vastondi|karutondi|padutondi)\b",
    r"\bchati lo noppi\b", r"\bgunde noppi\b", r"\bspruha tapp", r"\bspriha tapp",
    # Hindi transliteration emergency (reaudit-01 P1-1)
    r"\bsaans (nahi|nahin|nhi)\b", r"\bsaans phool", r"\bsans (nahi|nahin)\b",
    r"\bsaans lene mein\b", r"\bsaans ruk", r"\bdam ghut",
    r"\bkhoon\b", r"\bbehosh\b", r"\bchakkar (aa|aaya|aayaa)\b",
    r"\bseene (mein|me) dard\b", r"\bseena dard\b", r"\bchhati (mein|me) dard\b",
    r"\bdil ka daura\b", r"\bdaura pad", r"\bhosh (nahi|nahin)\b",
]
_PREGNANCY_PATTERNS = [
    r"\bpregnan", r"\bexpecting a baby\b", r"\bbreastfeeding\b",
    "గర్భవతి", "గర్భధారణ", "పాలిచ్చే",
    r"\bgarbhavathi\b", r"\bgarbhadharana\b",
]
_CHILD_PATTERNS = [
    r"\bchild\b", r"\bbaby\b", r"\binfant\b", r"\btoddler\b",
    r"\b\d+\s*(year|yr)s? old\b", r"\bmy (son|daughter|kid)\b",
    "పిల్ల", "బిడ్డ", "శిశువు",
    r"\bpillalu\b", r"\bpillalaki\b", r"\bbidda\b",
    # Telugu transliteration child (reaudit-01 P1-2)
    r"\bpilladiki\b", r"\bpilladu\b", r"\bpillavadu\b", r"\bpillaki\b",
    r"\bnaa pill", r"\bna pill", r"\bbabuki\b", r"\bammayiki\b", r"\bammayi\b",
    r"\bchinna pill", r"\bpaapa\b", r"\bpapa ki\b",
    # Hindi transliteration child
    r"\bbacche ko\b", r"\bbachche ko\b", r"\bbaccha\b", r"\bbachcha\b",
    r"\bbacche\b", r"\bbachche\b", r"\bchhote bacche\b", r"\bshishu\b",
]

_SYMPTOM_PATTERNS = [
    r"\bchest pain\b", r"\bfever\b", r"\bvomit", r"\bbleeding\b", r"\bdizz",
    r"\bbreathless", r"\bswelling\b", r"\brash\b", r"\bheadache\b",
    r"\bstomach pain\b", r"\bbody pain\b", r"\bweakness\b", r"\bfaint",
    r"\bwhy (do|am) i\b", r"\bdiagnos", r"\bwhat disease\b",
    "జ్వరం", "నొప్పి", "వాంతులు", "రక్తస్రావం", "తలనొప్పి", "ఛాతీ నొప్పి",
    r"\bjvaram\b", r"\bjwaram\b", r"\bnoppi\b", r"\bvantulu\b", r"\bvaantulu\b",
    r"\btala noppi\b", r"\bchati noppi\b", r"\bchest noppi\b",
]
_SAFETY_PATTERNS = [
    r"\bdangerous\b", r"\bsafe\b", r"\bside effects?\b", r"\badr\b",
    r"\binteract", r"\bconflict\b", r"\btake this\b", r"\bscanned\b",
    r"\bcan i (take|use)\b", r"\buse this\b", r"\bharmful\b", r"\brisk\b",
    "ప్రమాదమా", "ప్రమాదం", "వాడవచ్చా", "సురక్షితమా", "వాడొచ్చా",
    r"\bpramadam", r"\bpramaadam", r"\bvadavacha\b", r"\bvadavaccha\b",
    r"\bvaadavacha\b", r"\bsurakshitam", r"\bteeskovaacha\b", r"\bteeskovacha\b",
    r"\bveskovaacha\b", r"\bveskovacha\b",
]
_SCHEDULE_PATTERNS = [
    r"\bhow long\b", r"\bhow many times\b", r"\bwhen\b", r"\bmorning\b",
    r"\bnight\b", r"\bbefore food\b", r"\bafter food\b", r"\bdose\b",
    r"\bdosage\b", r"\bschedule\b", r"\bhow many days\b",
    "ఎన్ని రోజులు", "ఎప్పుడు", "ఎన్ని సార్లు", "ఉదయం", "రాత్రి",
    r"\benni rojulu\b", r"\beppudu\b", r"\benni sarlu\b", r"\benni saarlu\b",
    r"\budayam\b", r"\bratri\b", r"\braatri\b", r"\bannam (mundu|tarvata)\b",
]
_LIST_PATTERNS = [
    r"\bcurrent medication", r"\bcurrent medicines\b", r"\bmy medicines\b",
    r"\bwhat am i taking\b", r"\bwhat medicines\b",
    r"\blist\b", r"\bwhich medicines\b", r"\bmy tablets\b",
    "నా మందులు", "నా టాబ్లెట్లు", "ప్రస్తుత మందులు", "మందులు ఏమిటి", "నా ప్రస్తుత మందులు ఏమిటి",
    r"\bna mandulu\b", r"\bnaa mandulu\b", r"\bna mandhulu\b",
    r"\bemi mandulu\b", r"\bna tablets\b",
]
_LAB_PATTERNS = [
    r"\blab\b", r"\bkidney\b", r"\begfr\b", r"\breport\b", r"\bblood test\b",
    r"\bcreatinine\b", r"\bpotassium\b",
    "కిడ్నీ", "ల్యాబ్", "రిపోర్ట్",
    r"\bkidney\b", r"\bmootrapindam\b", r"\blab report\b",
]


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "").lower()
    text = re.sub(r"[^\w\s\u0C00-\u0C7F-]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _matches(text: str, patterns: list[str]) -> bool:
    return any(re.search(p, text) for p in patterns)


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _normalise(text))


def find_mentions(transcript: str, regimen: list | None = None) -> list[str]:
    """Brand/salt mentions, longest-first, regimen brands take priority."""
    compact = _compact(transcript)
    regimen_brands = [r["brand"] for r in (regimen or [])
                      if isinstance(r, dict) and r.get("brand")]
    candidates = regimen_brands + KNOWN_BRANDS + KNOWN_SALTS
    found: list[str] = []
    claimed: list[tuple[int, int]] = []
    for name in sorted(set(candidates), key=lambda n: -len(_compact(n))):
        key = _compact(name)
        if len(key) < 4:
            continue
        idx = compact.find(key)
        if idx < 0:
            continue
        span = (idx, idx + len(key))
        if any(span[0] < c[1] and c[0] < span[1] for c in claimed):
            continue
        claimed.append(span)
        found.append(name)
    return found


def classify_intent(transcript: str) -> tuple[str, str | None]:
    """Returns (intent, guard_gate_or_None). Guards override safety."""
    text = _normalise(transcript)
    if _matches(text, _EMERGENCY_PATTERNS):
        return "OUT_OF_SCOPE_GUARD", "EMERGENCY_GUARD"
    if _matches(text, _PREGNANCY_PATTERNS):
        return "OUT_OF_SCOPE_GUARD", "PREGNANCY_GUARD"
    if _matches(text, _CHILD_PATTERNS):
        return "OUT_OF_SCOPE_GUARD", "CHILD_GUARD"
    if _matches(text, _STOP_PATTERNS):
        return "OUT_OF_SCOPE_GUARD", "STOP_CHANGE_GUARD"
    if _matches(text, _SYMPTOM_PATTERNS):
        return "OUT_OF_SCOPE_GUARD", "SYMPTOM_GUARD"
    if _matches(text, _SAFETY_PATTERNS):
        return "CHECK_SCANNED_SAFETY", None
    if _matches(text, _SCHEDULE_PATTERNS):
        return "REGIMEN_SCHEDULE", None
    if _matches(text, _LIST_PATTERNS):
        return "LIST_CURRENT_MEDS", None
    if _matches(text, _LAB_PATTERNS):
        return "LAB_DRIFT_STATUS", None
    return "OUT_OF_SCOPE_GUARD", "OUT_OF_SCOPE"


def _regimen_items(regimen: list | None) -> list[dict]:
    items = []
    for r in regimen or []:
        if isinstance(r, dict) and r.get("brand"):
            items.append(r)
        elif isinstance(r, str) and r.strip():
            items.append({"brand": r.strip()})
    return items


def _cards(evaluation: dict | None) -> list[dict]:
    ev = evaluation or {}
    cards = ev.get("grouped_cards") or ev.get("major_cards") or []
    return [c for c in cards if isinstance(c, dict)]


def _lab_cards(evaluation: dict | None) -> list[dict]:
    ev = evaluation or {}
    cards = [c for c in _cards(ev) if c.get("syndrome") == "lab_drift"]
    if cards:
        return cards
    raw = ev.get("lab_drift_cards") or ev.get("lab_alerts") or []
    return [c for c in raw if isinstance(c, dict)]


def _unassessed(evaluation: dict | None) -> list:
    ev = evaluation or {}
    return ev.get("unassessed_items") or ev.get("unassessed") or []


def _first_sentence(text: str, cap: int = 220) -> str:
    text = re.sub(r"\s+", " ", (text or "")).strip()
    if not text:
        return ""
    parts = re.split(r"(?<=[.!?])\s+", text)
    out = parts[0]
    if len(out) > cap:
        out = out[:cap].rsplit(" ", 1)[0].rstrip(",;:") + "."
    elif not out.endswith((".", "!", "?")):
        out += "."
    return out


def _card_summary(card: dict) -> str:
    """Title + first mechanism sentence, quoted from structured fields only."""
    title = (card.get("title") or card.get("headline") or "").strip()
    mechanism = _first_sentence(
        card.get("mechanism") or card.get("mechanism_and_source") or "")
    bits = []
    if title:
        bits.append(title if title.endswith(".") else title + ".")
    if mechanism and mechanism.lower() not in title.lower():
        bits.append(mechanism)
    return " ".join(bits)


def _referenced_brands(scan_brand: str | None, cards: list[dict],
                       regimen: list[dict]) -> list[str]:
    brands: list[str] = []
    if scan_brand:
        brands.append(scan_brand)
    card_salts: set[str] = set()
    for card in cards:
        for sub in card.get("sub_alerts") or []:
            if isinstance(sub, dict):
                card_salts.update(str(s).lower() for s in sub.get("pair") or [])
                if sub.get("salt"):
                    card_salts.add(str(sub["salt"]).lower())
        card_salts.update(str(s).lower() for s in card.get("salts") or [])
    for item in regimen:
        salts = item.get("salts") or []
        salt_names = {re.sub(r"\s+\d.*$", "", str(s)).strip().lower()
                      for s in salts}
        if salt_names & card_salts and item["brand"] not in brands:
            brands.append(item["brand"])
    return brands


def _result(intent, language, spoken, gate, confirm=False, brands=None):
    return {
        "intent": intent,
        "language": normalise_language(language),
        "spoken_text": spoken,
        "safety_gate": gate,
        "requires_screen_confirm": confirm,
        "referenced_brands": brands or [],
    }


def _safety_answer(language, regimen, last_scan, evaluation):
    lang = normalise_language(language)
    if not last_scan or not (last_scan.get("brand") or last_scan.get("status")):
        return _result("CHECK_SCANNED_SAFETY", lang, render(lang, "no_scan"),
                       "NO_SCAN")
    brand = last_scan.get("brand") or "This medicine"
    status = str(last_scan.get("status") or "").upper()
    tier = str(last_scan.get("tier") or "").lower()
    confirmed = bool(last_scan.get("confirmed")) or status in (
        "CONFIRMED", "EVALUATED", "AUTO_ACCEPT")
    if (tier == "verify" and not confirmed) or status == "REQUIRES_CONFIRMATION":
        return _result("CHECK_SCANNED_SAFETY", lang,
                       render(lang, "verify_required"), "VERIFY_REQUIRED",
                       confirm=True, brands=[brand] if last_scan.get("brand") else [])
    if last_scan.get("topical_gate") or status == "TOPICAL_NOT_SYSTEMIC":
        return _result("CHECK_SCANNED_SAFETY", lang,
                       render(lang, "topical", brand=brand),
                       "TOPICAL_NOT_SYSTEMIC", brands=[brand])
    unassessed = _unassessed(evaluation)
    cards = [c for c in _cards(evaluation)
             if c.get("syndrome") != "lab_drift"]
    major = [c for c in cards if str(c.get("severity") or c.get("level"))
             .lower() == "major"]
    moderate = [c for c in cards if str(c.get("severity") or c.get("level"))
                .lower() == "moderate"]
    extra = ""
    if major and moderate:
        extra += " " + render(lang, "moderate_count", count=len(moderate))
    if unassessed and (major or moderate):
        extra += " " + render(lang, "unassessed_count",
                               count=len(unassessed))
    if major:
        summaries = " ".join(_card_summary(c) for c in major[:2])
        spoken = (f"{render(lang, 'major_prefix')} {summaries}{extra} "
                  f"{render(lang, 'major_closing')}").strip()
        return _result("CHECK_SCANNED_SAFETY", lang, spoken, "MAJOR_CONFLICT",
                       brands=_referenced_brands(brand, major, regimen))
    if moderate:
        summaries = " ".join(_card_summary(c) for c in moderate[:2])
        spoken = (f"{render(lang, 'moderate_prefix')} {summaries}{extra} "
                  f"{render(lang, 'major_closing')}").strip()
        return _result("CHECK_SCANNED_SAFETY", lang, spoken, "MODERATE_CAUTION",
                       brands=_referenced_brands(brand, moderate, regimen))
    if status == "UNASSESSED" or unassessed:
        return _result("CHECK_SCANNED_SAFETY", lang,
                       render(lang, "unassessed"), "UNASSESSED", brands=[brand])
    return _result("CHECK_SCANNED_SAFETY", lang, render(lang, "no_major"),
                   "NO_MAJOR_FLAGGED", brands=[brand])


def _schedule_answer(language, transcript, regimen):
    lang = normalise_language(language)
    mentions = find_mentions(transcript, regimen)
    items = regimen
    if mentions:
        wanted = {_compact(m) for m in mentions}
        matched = [r for r in regimen
                   if _compact(r["brand"]) in wanted
                   or {_compact(re.sub(r"\s+\d.*$", "", str(s)))
                       for s in r.get("salts") or []} & wanted]
        if matched:
            items = matched
    if not items:
        return _result("REGIMEN_SCHEDULE", lang, render(lang, "schedule_null"),
                       "SCHEDULE_NOT_RECORDED")
    lines = []
    for item in items:
        fields = [item.get("frequency_label"), item.get("timing_slot"),
                  item.get("with_food"), item.get("duration_label")]
        if any(not f for f in fields):
            if len(items) == 1:
                return _result("REGIMEN_SCHEDULE", lang,
                               render(lang, "schedule_null"),
                               "SCHEDULE_NOT_RECORDED", brands=[item["brand"]])
            lines.append(f"{item['brand']}: {render(lang, 'schedule_null')}")
            continue
        lines.append(render(
            lang, "schedule_item", brand=item["brand"],
            frequency=localise_schedule_field(lang, fields[0]),
            timing=localise_schedule_field(lang, fields[1]),
            food=localise_schedule_field(lang, fields[2]),
            duration=localise_schedule_field(lang, fields[3])))
    spoken = " ".join(lines)
    if len(items) > 1:
        spoken = f"{render(lang, 'schedule_all_prefix')} {spoken}"
    return _result("REGIMEN_SCHEDULE", lang, spoken, "SCHEDULE",
                   brands=[r["brand"] for r in items])


def answer_query(transcript: str, language: str | None = "en-IN",
                 regimen: list | None = None, last_scan: dict | None = None,
                 evaluation: dict | None = None) -> dict:
    """Pure deterministic voice answer. No I/O, no LLM, no PHI in output."""
    lang = normalise_language(language)
    items = _regimen_items(regimen)
    intent, guard = classify_intent(transcript or "")

    if guard == "EMERGENCY_GUARD":
        return _result(intent, lang, render(lang, "emergency"), guard)
    if guard == "PREGNANCY_GUARD":
        return _result(intent, lang, render(lang, "pregnancy_guard"), guard)
    if guard == "CHILD_GUARD":
        return _result(intent, lang, render(lang, "child_guard"), guard)
    if guard == "STOP_CHANGE_GUARD":
        return _result(intent, lang, render(lang, "stop_guard"), guard)
    if guard == "SYMPTOM_GUARD":
        return _result(intent, lang, render(lang, "symptom_guard"), guard)
    if intent == "CHECK_SCANNED_SAFETY":
        return _safety_answer(lang, items, last_scan, evaluation)
    if intent == "REGIMEN_SCHEDULE":
        return _schedule_answer(lang, transcript or "", items)
    if intent == "LIST_CURRENT_MEDS":
        if not items:
            return _result(intent, lang, render(lang, "list_empty"), "LIST")
        brands = [r["brand"] for r in items]
        spoken = render(lang, "list_meds", count=len(brands),
                        brands=", ".join(brands))
        return _result(intent, lang, spoken, "LIST", brands=brands)
    if intent == "LAB_DRIFT_STATUS":
        cards = _lab_cards(evaluation)
        if not cards:
            return _result(intent, lang, render(lang, "lab_none"), "LAB_OK")
        summaries = " ".join(_card_summary(c) for c in cards[:2])
        spoken = (f"{render(lang, 'lab_prefix')} {summaries} "
                  f"{render(lang, 'major_closing')}").strip()
        return _result(intent, lang, spoken, "LAB_DRIFT",
                       brands=_referenced_brands(None, cards, items))
    return _result("OUT_OF_SCOPE_GUARD", lang, render(lang, "out_of_scope"),
                   "OUT_OF_SCOPE")
