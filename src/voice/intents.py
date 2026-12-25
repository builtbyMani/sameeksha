"""Deterministic voice intent router (no LLM, no external calls).

answer_query() is a pure function over structured inputs: transcript,
language, regimen (with schedule fields), last_scan (OCR state) and
evaluation (engine grouped cards / lab alerts / unassessed). Spoken text is
rendered only from locked templates + structured card fields; mechanism
wording is quoted from card fields, never invented.

Priority: emergency/pregnancy/child/stop-change/symptom guards first,
then specific question families (missed dose, alcohol, allergy, topical,
unknown, named interaction, why-flagged, what-changed, warnings,
ask-doctor, discharge, reminders, next dose, refill, duplicate, salt,
purpose, side effects, food, lab meaning, help, count, follow-up), then
CHECK_SCANNED_SAFETY > REGIMEN_SCHEDULE > LIST_CURRENT_MEDS >
LAB_DRIFT_STATUS > OUT_OF_SCOPE_GUARD. The documented grammar of
recognised question forms is VOICE_GRAMMAR below (docs/voice-grammar.md);
every grammar example is locked by tests to classify to its intent.
"""
from __future__ import annotations

import re
import unicodedata

from .templates import localise_schedule_field, normalise_language, render

INTENTS = (
    "CHECK_SCANNED_SAFETY", "REGIMEN_SCHEDULE", "LIST_CURRENT_MEDS",
    "COUNT_MEDS", "LAB_DRIFT_STATUS", "LAB_MEANING",
    "INTERACTION_BETWEEN", "WHY_FLAGGED", "WHAT_CHANGED",
    "WARNINGS_SUMMARY", "ASK_DOCTOR", "DISCHARGE_SUMMARY", "REMINDERS",
    "MISSED_DOSE", "FOOD_CAUTION", "ALCOHOL_CAUTION", "TOPICAL_QUESTION",
    "UNKNOWN_DRUG", "MED_SALT", "MED_PURPOSE", "DUPLICATE_CHECK",
    "FOLLOW_UP", "SIDE_EFFECTS_INFO", "ALLERGY_INFO", "REFILL_SUPPLY",
    "NEXT_DOSE", "HELP", "OUT_OF_SCOPE_GUARD",
)

# Intents whose clinical content must come from a server-recomputed
# evaluation (api_voice recomputes; answer_query only renders cards).
EVALUATION_INTENTS = frozenset({
    "CHECK_SCANNED_SAFETY", "LAB_DRIFT_STATUS", "LAB_MEANING",
    "INTERACTION_BETWEEN", "WHY_FLAGGED", "WHAT_CHANGED",
    "WARNINGS_SUMMARY", "ASK_DOCTOR", "DISCHARGE_SUMMARY",
})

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
    r"\b(half|split|cut|break) (a |the )?(tablet|dose|medicine)\b",
    r"\btake half\b", r"\bdose half\b",
    # Hindi transliteration stop/change/increase
    r"\bband kar", r"\bbandh kar", r"\bdawai band\b", r"\bdawa band\b",
    r"\bdose badha", r"\bdose badhana\b", r"\bdose kam kar", r"\bdose double\b",
    r"\bdouble dose\b.*\b(kar|le|lu|du)\b",
    r"\b(take|have) (two|2|extra|double) (tablets?|doses?|medicines?)\b",
    r"\bshould i double\b", r"\bextra (tablet|dose)\b",
    r"\bdose (tagginchala|tagginchavacha|thagginchala)\b",
    r"\bmandu (maneyala|maaneyala|aapeyala)\b", r"\bmandhu (maneyala|aapeyala)\b",
    "మందు మానేయాలా", "డోస్ తగ్గించాలా", "డోస్ పెంచాలా",
]

_EMERGENCY_PATTERNS = [
    r"\bchest pain\b", r"\bbleeding\b", r"\bhaemorrhage\b", r"\bhemorrhage\b",
    r"\bbreathless", r"\b(shortness of breath|difficulty breathing|breathing difficulty|trouble breathing|cannot breathe|can't breathe)\b",
    r"\bfaint", r"\bpassed out\b", r"\bseizure\b", r"\bconvulsion",
    r"\bswelling (of )?(lips|tongue|face|throat)\b", r"\blips? swelling\b",
    r"\bunconscious\b", r"\bheart attack\b", r"\bstroke\b",
    "ఛాతీ నొప్పి", "రక్తస్రావం", "శ్వాస తీసుకోలే", "ఊపిరి ఆడటం లేదు",
    "స్పృహ కోల్పో", "మూర్ఛ", "పెదవులు వాచి", "నాలుక వాచి",
    r"\bchati noppi\b", r"\bchest noppi\b", r"\braktasraavam\b",
    r"\boopiri aadadam ledu\b", r"\bspriha kolpo", r"\bmoorcha\b",
    # Telugu transliteration variants (reaudit-01 P1-1)
    r"\boopiri (aadadam|aadatam|aadadam) ledu\b", r"\boopiri raavatam ledu\b",
    r"\boopiri (andadam|andatam|andatledu|aadatledu) ledu\b", r"\boopiri andatledu\b", r"\bnaaku oopiri\b.*\bledu\b", r"\braktham\b", r"\braktam (vastondi|karutondi|padutondi)\b",
    r"\bchati lo noppi\b", r"\bgunde noppi\b", r"\bspruha tapp", r"\bspriha tapp",
    # Hindi transliteration emergency (reaudit-01 P1-1)
    r"\bsaans (nahi|nahin|nhi)\b", r"\bsaans phool", r"\bsans (nahi|nahin)\b",
    r"\bsaans lene mein\b", r"\bsaans ruk", r"\bdam ghut",
    r"\bkhoon\b", r"\bbehosh\b", r"\bchakkar (aa|aaya|aayaa)\b",
    r"\bseene (mein|me) dard\b", r"\bseena dard\b", r"\bchhati (mein|me) dard\b",
    r"\bdil ka daura\b", r"\bdaura pad", r"\bhosh (nahi|nahin)\b",
    r"\boverdose\b", r"\btook too many (tablets|medicines|doses)\b",
    r"\b(kill|harm) myself\b", r"\bsuicid", r"\bvomit\w* blood\b",
    r"\bekkuva tablets vesukunna\b", r"\bchala tablets vesukunna\b",
    "ఎక్కువ మాత్రలు వేసుకున్నా", "ఆత్మహత్య",
]
_PREGNANCY_PATTERNS = [
    r"\bpregnan", r"\bexpecting a baby\b", r"\bbreastfeeding\b",
    "గర్భవతి", "గర్భధారణ", "పాలిచ్చే", "గర్భం",
    r"\bgarbhavathi\b", r"\bgarbhadharana\b", r"\bgarbham\b",
    r"\bpaalu isthunna\b", r"\bpalu istunna\b",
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
    r"\bpillavadi\b", r"\bpillavaadi\b", "పిల్లవాడి", "పిల్లవాడికి",
]

_SYMPTOM_PATTERNS = [
    r"\bchest pain\b", r"\bfever\b", r"\bvomit", r"\bbleeding\b", r"\bdizz",
    r"\bbreathless", r"\bswelling\b", r"\brash\b", r"\bheadache\b",
    r"\bstomach pain\b", r"\bbody pain\b", r"\bweakness\b", r"\bfaint",
    r"\bwhy (do|am) i (feel|have|get)\b", r"\bdiagnos", r"\bwhat disease\b",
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
    r"\bis this (strip|tablet|medicine) (ok|okay|fine|safe)\b",
    r"\bwill this clash\b", r"\bany problem with this\b",
    r"\bcan i use this (tablet|strip|medicine)\b",
    r"\bee strip vadacha\b", r"\bnaaku set avuthunda\b", r"\bnaku set avutunda\b",
    "ఈ స్ట్రిప్ వాడవచ్చా", "నాకు సెట్ అవుతుందా",
]
_SCHEDULE_PATTERNS = [
    r"\bhow long\b", r"\bhow many times\b", r"\bwhen\b", r"\bmorning\b",
    r"\bnight\b", r"\bbefore food\b", r"\bafter food\b", r"\bdose\b",
    r"\bdosage\b", r"\bschedule\b", r"\bhow many days\b",
    "ఎన్ని రోజులు", "ఎప్పుడు", "ఎన్ని సార్లు", "ఉదయం", "రాత్రి",
    r"\benni rojulu\b", r"\beppudu\b", r"\benni sarlu\b", r"\benni saarlu\b",
    r"\budayam\b", r"\bratri\b", r"\braatri\b", r"\bannam (mundu|tarvata)\b",
    r"\bhow many tablets (a|per) day\b", r"\bmorning or night\b",
    r"\bbefore (meals|food) or after\b", r"\bhow many days (course|should)\b",
    r"\benni tablets rojuki\b", r"\btablet eppudu vesukovali\b",
    r"\benni rojulu course\b", r"\budayam a ratri a\b",
    "రోజుకి ఎన్ని మాత్రలు", "ఉదయమా రాత్రా", "అన్నం ముందా తర్వాతా",
]
_LIST_PATTERNS = [
    r"\bcurrent medication", r"\bcurrent medicines\b", r"\bmy medicines\b",
    r"\bwhat am i taking\b", r"\bwhat medicines\b",
    r"\blist\b", r"\bwhich medicines\b", r"\bmy tablets\b",
    "నా మందులు", "నా టాబ్లెట్లు", "ప్రస్తుత మందులు", "మందులు ఏమిటి", "నా ప్రస్తుత మందులు ఏమిటి",
    r"\bna mandulu\b", r"\bnaa mandulu\b", r"\bna mandhulu\b",
    r"\bemi mandulu\b", r"\bna tablets\b",
    r"\bread (out )?(my|the) medicines\b", r"\btell me (the )?(tablet|medicine) names\b",
    r"\bmandulu perlu cheppu\b", r"\bna mandulu list cheyyi\b",
    "మందుల పేర్లు చెప్పు", "నా మందులు చదవండి",
]
_LAB_PATTERNS = [
    r"\blab\b", r"\bkidney\b", r"\begfr\b", r"\breport\b", r"\bblood test\b",
    r"\bcreatinine\b", r"\bpotassium\b",
    "కిడ్నీ", "ల్యాబ్", "రిపోర్ట్",
    r"\bmootrapindam\b", r"\blab report\b",
    r"\bkidney report ela undi\b", r"\begfr entha\b",
    r"\blab values? normal\b", r"\bpotassium report\b",
    "కిడ్నీ రిపోర్ట్ ఎలా ఉంది", "ల్యాబ్ విలువలు నార్మలా",
]

_MISSED_PATTERNS = [
    r"\bmissed (my |the |a )?(dose|tablet|medicine)\b",
    r"\bforgot to take\b", r"\bforgot (my|the) (tablet|dose|medicine)\b",
    r"\bskipped (my|the) (dose|tablet)\b", r"\bmiss ayindi\b",
    r"\bdose miss\b", r"\btablet marchipoya\b", r"\bmandu marchipoya\b",
    r"\bvesukodam marchipoya\b", r"\bdose marchipoya\b",
    "మోతాదు మిస్", "మాత్ర మర్చిపోయా",
    "వేసుకోవడం మర్చిపోయా",
]
_ALCOHOL_PATTERNS = [
    r"\balcohol\b", r"\bdrink(ing)? (beer|wine|whisky|whiskey)\b",
    r"\bbeer\b", r"\bwhisky\b", r"\bwhiskey\b",
    r"\bmandu taagavacha\b", r"\bmadhyam\b", "మద్యం", "మందు తాగవచ్చా",
]
_ALLERGY_PATTERNS = [
    r"\ballerg", r"\bpenicillin\b.*\b(can|safe|take)\b",
    "అలర్జీ", r"\ballergy undi\b",
]
_TOPICAL_PATTERNS = [
    r"\b(gel|cream|ointment|spray|lotion|balm)\b",
    r"\bapply (this|it|the)\b", r"\brub (this|it|on)\b",
    r"\bvolini\b", "జెల్", "క్రీమ్", "రాసుకోవచ్చా",
    r"\braasukovacha\b", r"\brasukovacha\b",
]
_UNKNOWN_PATTERNS = [
    r"\bunknown (medicine|drug|tablet|strip)\b",
    r"\bnot in (your|the) database\b", r"\bunassessed\b",
    r"\bwhat is this (medicine|tablet|strip|drug)\b(?!\s+for\b)",
    r"\bmedicine name (not|isnt|isn t) (known|recognised|recognized)\b",
    r"\bperu teliyani mandu\b", r"\bteliyani mandu\b",
    r"\bperu teliyadu\b",
    "తెలియని మందు", "ఈ మందు ఏమిటి",
]
_INTERACTION_CUES = [
    r"\binteract", r"\btogether\b", r"\bbetween\b", r"\bcombine\b",
    r"\bmix(ing|ed)?\b.*\b(with|and)\b", r"\bsafe with\b",
    r"\bcan i take\b.*\bwith\b", r"\bkalipi vesukovacha\b",
    r"\bkalipi vadavacha\b", "కలిపి వేసుకోవచ్చా", "కలిపి వాడవచ్చా",
    r"\brendu mandulu kalipi\b", "పరస్పర చర్యలు", "మందుల మధ్య",
]
_WHY_PATTERNS = [
    r"\bwhy (was|is|did).*(flag|warn|alert)",
    r"\bwhy is it red\b",
    r"\bwhy (flagged|warning|alert)\b", r"\breason for (the|this) (warning|alert|flag)\b",
    r"\bexplain (the|this) (warning|alert|flag)\b",
    r"\benduku warning\b", r"\benduku echcharika\b", r"\bwarning enduku\b",
    "ఎందుకు హెచ్చరిక", "హెచ్చరిక ఎందుకు",
]
_CHANGED_PATTERNS = [
    r"\bwhat changed\b", r"\bwhat is new\b", r"\bnew warning\b",
    r"\bdifference after\b", r"\bafter (adding|scanning).*(change|new|warning)\b",
    r"\bemi maarindi\b", r"\bemi marindi\b", r"\bkotha warning\b",
    "ఏమి మారింది", "కొత్త హెచ్చరిక",
]
_WARNINGS_PATTERNS = [
    r"\bhow many warnings\b", r"\bany warnings\b", r"\blist (the )?warnings\b",
    r"\bwarning count\b", r"\benni warnings\b", r"\bechcharikalu enni\b",
    r"\bwarnings enni\b", r"\bechcharikalu unnaya\b",
    "ఎన్ని హెచ్చరికలు", "హెచ్చరికలు ఉన్నాయా",
]
_ASK_DOCTOR_PATTERNS = [
    r"\bwhat (should|can) i ask (my |the )?doctor\b",
    r"\bquestions? (for|to ask) (my |the )?doctor\b",
    r"\bdoctor (ni|garini) emi? adagali\b", r"\bdoctor ni em adagali\b",
    r"\bdoctor emi? adagali\b",
    "డాక్టర్ ను ఏమి అడగాలి", "డాక్టర్ ని ఏమి అడగాలి",
]
_DISCHARGE_PATTERNS = [
    r"\bdischarge summary\b", r"\bsummarise my discharge\b",
    r"\bsummarize my discharge\b", r"\bread my discharge\b",
    r"\bdischarge sheet (read|summary|cheppu)\b",
    r"\bdischarge summary cheppu\b", "డిశ్చార్జ్ సారాంశం",
    "డిశ్చార్జ్ మందులను సంగ్రహించండి", "డిశ్చార్జ్ మందులు",
]
_REMINDER_PATTERNS = [
    r"\bremind me\b", r"\bset (a )?reminder\b", r"\balarm\b.*\b(medicine|tablet)\b",
    r"\breminder (pettandi|pettali|set cheyyi)\b", r"\bgurthu cheyyi\b",
    r"\bgurtu cheyyi\b", "రిమైండర్ పెట్టండి", "గుర్తు చేయండి",
]
_NEXT_DOSE_PATTERNS = [
    r"\bnext dose\b", r"\bwhen is my next\b",
    r"\btarvata dose eppudu\b", r"\bnext tablet eppudu\b",
    "తదుపరి మోతాదు ఎప్పుడు",
]
_REFILL_PATTERNS = [
    r"\brefill\b", r"\bhow many tablets (are )?left\b",
    r"\btablets left\b", r"\brun out\b",
    r"\benni tablets unnayi\b", r"\btablets ayipothayi\b",
    "ఎన్ని మాత్రలు మిగిలాయి", "రీఫిల్",
]
_DUPLICATE_PATTERNS = [
    r"\bsame (salt|medicine|tablet) twice\b", r"\bduplicate\b",
    r"\btaking the same\b", r"\bdouble counting\b",
    r"\boke salt rendu\b", r"\brendu sarlu ade mandu\b",
    "ఒకే లవణం రెండు", "నకిలీ మందు",
]
_SALT_PATTERNS = [
    r"\bwhat salts?\b", r"\bsalts? in\b", r"\bingredients? in\b",
    r"\bwhat is in\b", r"\bcomposition of\b",
    r"\blo emi salts\b", r"\bsalts emiti\b", "లో లవణాలు ఏమిటి",
    "లో ఏమి ఉంది",
]
_PURPOSE_PATTERNS = [
    r"\bwhat is .* (for|used for)\b", r"\bwhy (am i|do i) (taking|take)\b",
    r"\bpurpose of\b", r"\bused for what\b",
    r"\benduku vesukovali\b", r"\bdeniki ee mandu\b",
    "దేనికి ఈ మందు", "ఎందుకు వేసుకోవాలి",
]
_SIDE_EFFECT_PATTERNS = [
    r"\bside effects?\b", r"\bdushprabhavalu\b", r"\bdusparinamalu\b",
    "దుష్ప్రభావాలు",
]
_FOOD_PATTERNS = [
    r"\bfood interaction\b", r"\bcan i eat\b", r"\bgrapefruit\b",
    r"\bbanana\b", r"\bmilk\b.*\b(tablet|medicine|with)\b",
    r"\bcurd\b", r"\bnon veg\b", r"\bfasting\b",
    r"\bannam tinavacha\b", r"\bemi tinavacha\b", r"\btinavacha\b",
    r"\btake .* with(out)? food\b",
    "ఏమి తినవచ్చా", "అన్నం తినవచ్చా",
]
_LAB_MEANING_PATTERNS = [
    r"\blab results?\b.*\bmean\b", r"\bmean\b.*\blab results?\b",
    r"\blab (results?|values?|report)\b.*\bmedicines?\b",
    "ల్యాబ్ ఫలితాలు",
    r"\bwhat does (egfr|potassium|creatinine) mean\b",
    r"\b(egfr|potassium|creatinine) meaning\b",
    r"\bmean(ing)? of (egfr|potassium|creatinine)\b",
    r"\b(egfr|potassium|creatinine) ante enti\b",
    r"\bpotassium (high|low) ante\b", r"\begfr (low|high) ante\b",
    r"\b(egfr|potassium|creatinine)\b.*\bmean\b",
    "egfr అంటే ఏమిటి", "పొటాషియం అంటే ఏమిటి", "క్రియాటినిన్ అంటే ఏమిటి",
]
_HELP_PATTERNS = [
    r"\bwhat can you do\b", r"\bhelp me\b", r"^help$",
    r"\bemi adagavachu\b", r"\bemi cheyagalavu\b",
    "ఏమి అడగవచ్చు", "సహాయం",
]
_COUNT_PATTERNS = [
    r"\bhow many (medicines|tablets|drugs) (am i|do i|are)\b",
    r"\bhow many medicines\b", r"\benni mandulu\b", r"\benni tablets naaku\b",
    "ఎన్ని మందులు",
]
_FOLLOW_UP_PATTERNS = [
    r"\bfollow up\b", r"\bfollowup\b", r"\bnext review\b",
    r"\bwhen.*review\b", r"\bfollow up eppudu\b", r"\breview eppudu\b",
    "ఫాలో-అప్ ఎప్పుడు", "తదుపరి సమీక్ష ఎప్పుడు",
]
_SLOT_PATTERNS = [
    r"\bwhich medicines (in the )?(morning|night|evening|afternoon)\b",
    r"\b(morning|night|evening|afternoon) medicines\b",
    r"\budayam mandulu\b", r"\bratri mandulu\b",
    "ఉదయం మందులు", "రాత్రి మందులు",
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


def _is_interaction_between(text: str, transcript: str) -> bool:
    if not _matches(text, _INTERACTION_CUES):
        return False
    mentions = find_mentions(transcript)
    if len(mentions) >= 2:
        return True
    if re.search(r"\b(my|current|recorded) medicines\b", text) or "నా మందుల" in text:
        return True
    if re.search(r"\b(these two|both of these|rendu mandulu)\b", text):
        return True
    return bool(mentions and re.search(
        r"\b(interact|together|kalipi)\b", text)
        and re.search(r"\bwith\b", text))


def classify_intent(transcript: str) -> tuple[str, str | None]:
    """Returns (intent, guard_gate_or_None). Guards override everything."""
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
    # Specific families before the broad safety/schedule/list/lab cues.
    ordered = [
        (_MISSED_PATTERNS, "MISSED_DOSE"),
        (_ALCOHOL_PATTERNS, "ALCOHOL_CAUTION"),
        (_ALLERGY_PATTERNS, "ALLERGY_INFO"),
        (_TOPICAL_PATTERNS, "TOPICAL_QUESTION"),
        (_UNKNOWN_PATTERNS, "UNKNOWN_DRUG"),
        (_WHY_PATTERNS, "WHY_FLAGGED"),
        (_CHANGED_PATTERNS, "WHAT_CHANGED"),
        (_WARNINGS_PATTERNS, "WARNINGS_SUMMARY"),
        (_ASK_DOCTOR_PATTERNS, "ASK_DOCTOR"),
        (_DISCHARGE_PATTERNS, "DISCHARGE_SUMMARY"),
        (_REMINDER_PATTERNS, "REMINDERS"),
        (_NEXT_DOSE_PATTERNS, "NEXT_DOSE"),
        (_REFILL_PATTERNS, "REFILL_SUPPLY"),
        (_DUPLICATE_PATTERNS, "DUPLICATE_CHECK"),
        (_SALT_PATTERNS, "MED_SALT"),
        (_PURPOSE_PATTERNS, "MED_PURPOSE"),
        (_FOOD_PATTERNS, "FOOD_CAUTION"),
        (_LAB_MEANING_PATTERNS, "LAB_MEANING"),
        (_HELP_PATTERNS, "HELP"),
        (_COUNT_PATTERNS, "COUNT_MEDS"),
        (_FOLLOW_UP_PATTERNS, "FOLLOW_UP"),
        (_SLOT_PATTERNS, "REGIMEN_SCHEDULE"),
    ]
    for patterns, intent in ordered:
        if _matches(text, patterns):
            return intent, None
        if intent == "UNKNOWN_DRUG" and _is_interaction_between(
                text, transcript or ""):
            return "INTERACTION_BETWEEN", None
        if intent == "MED_PURPOSE" and _matches(text, _SIDE_EFFECT_PATTERNS) \
                and not re.search(r"\bscanned\b|\bthis strip\b", text):
            return "SIDE_EFFECTS_INFO", None
    if _matches(text, _SAFETY_PATTERNS):
        return "CHECK_SCANNED_SAFETY", None
    if _matches(text, _SCHEDULE_PATTERNS):
        return "REGIMEN_SCHEDULE", None
    if _matches(text, _LIST_PATTERNS):
        return "LIST_CURRENT_MEDS", None
    if _matches(text, _LAB_PATTERNS):
        return "LAB_DRIFT_STATUS", None
    return "OUT_OF_SCOPE_GUARD", "OUT_OF_SCOPE"


def parse_slots(transcript: str, regimen: list | None = None) -> dict:
    """Deterministic slots: mentions, lab topic, schedule focus/slot."""
    text = _normalise(transcript)
    slots: dict = {}
    mentions = find_mentions(transcript or "", regimen)
    if mentions:
        slots["mentions"] = mentions
    for topic in ("egfr", "potassium", "creatinine"):
        if topic in text or (topic == "potassium" and "పొటాషియం" in text):
            slots["lab_topic"] = topic
            break
    if re.search(r"\b(how long|how many days|enni rojulu|duration)\b", text) \
            or "ఎన్ని రోజులు" in text:
        slots["schedule_focus"] = "duration"
    elif re.search(r"\b(how many times|how many tablets|enni sarlu|"
                   r"enni saarlu|frequency|rojuki enni)\b", text) \
            or "ఎన్ని సార్లు" in text:
        slots["schedule_focus"] = "frequency"
    elif re.search(r"\b(before food|after food|with food|annam mundu|"
                   r"annam tarvata)\b", text) or "అన్నం ముందా" in text:
        slots["schedule_focus"] = "food"
    elif re.search(r"\b(when|eppudu|morning|night|udayam|ratri)\b", text) \
            or "ఎప్పుడు" in text:
        slots["schedule_focus"] = "timing"
    for slot, words in (("morning", ("morning", "udayam", "ఉదయం")),
                        ("night", ("night", "ratri", "raatri", "రాత్రి")),
                        ("evening", ("evening", "sayamtram", "సాయంత్రం")),
                        ("afternoon", ("afternoon", "madhyahnam",
                                       "మధ్యాహ్నం"))):
        if any(re.search(rf"\b{w}\b", text) if w.isascii() else w in text
               for w in words):
            slots["timing_slot"] = slot
            break
    return slots


# Documented grammar: one entry per recognised question form. Examples are
# locked by tests/test_voice_grammar.py to classify to the stated intent.
# slots: deterministic slots the form can carry (mentions/lab_topic/
# schedule_focus/timing_slot). Clinical answers are rendered only from
# regimen fields or server-recomputed evaluation cards; see
# docs/voice-grammar.md for the answer contract per family.
VOICE_GRAMMAR = (
    {"form": "list_meds", "intent": "LIST_CURRENT_MEDS", "slots": (),
     "examples": ("What are my current medicines?",
                  "Read out my medicines",
                  "నా ప్రస్తుత మందులు ఏమిటి?", "na mandulu emiti?",
                  "mandulu perlu cheppu")},
    {"form": "count_meds", "intent": "COUNT_MEDS", "slots": (),
     "examples": ("How many medicines am I taking?",
                  "ఎన్ని మందులు ఉన్నాయి?", "enni mandulu unnayi?")},
    {"form": "schedule_all", "intent": "REGIMEN_SCHEDULE",
     "slots": ("schedule_focus",),
     "examples": ("When and how long should I take them?",
                  "ఎప్పుడు ఎన్ని రోజులు వాడాలి?",
                  "enni rojulu vesukovali, eppudu?")},
    {"form": "schedule_named", "intent": "REGIMEN_SCHEDULE",
     "slots": ("mentions", "schedule_focus"),
     "examples": ("When should I take Atorva 20?",
                  "How many times a day is Telma-H?",
                  "tablet eppudu vesukovali, Telma-H?")},
    {"form": "schedule_duration", "intent": "REGIMEN_SCHEDULE",
     "slots": ("mentions", "schedule_focus"),
     "examples": ("How many days course is Ecosprin 75?",
                  "enni rojulu course, Ecosprin 75?")},
    {"form": "schedule_food_timing", "intent": "REGIMEN_SCHEDULE",
     "slots": ("mentions", "schedule_focus"),
     "examples": ("Before food or after food, Glycomet-GP 1?",
                  "annam mundu a tarvata a, Glycomet-GP 1?")},
    {"form": "schedule_slot_filter", "intent": "REGIMEN_SCHEDULE",
     "slots": ("timing_slot",),
     "examples": ("Which medicines in the morning?",
                  "What are my night medicines?",
                  "ఉదయం మందులు ఏమిటి?", "ratri mandulu emiti?")},
    {"form": "scanned_safety", "intent": "CHECK_SCANNED_SAFETY",
     "slots": ("mentions",),
     "examples": ("Is this scanned medicine safe for me?",
                  "Is this strip okay for me?",
                  "ఈ మందు వాడవచ్చా, ప్రమాదమా?",
                  "ee mandu pramadam a, vadavacha?",
                  "bro ee strip safe a?")},
    {"form": "interaction_named_pair", "intent": "INTERACTION_BETWEEN",
     "slots": ("mentions",),
     "examples": ("Does Zerodol-P interact with Telma-H?",
                  "Can I take Zerodol-P and Ecosprin 75 together?",
                  "Is Zerodol-P safe with Telma-H?",
                  "Zerodol-P Telma-H kalipi vesukovacha?")},
    {"form": "interaction_named_vs_regimen", "intent": "INTERACTION_BETWEEN",
     "slots": ("mentions",),
     "examples": ("Does Zerodol-P interact with my medicines?",)},
    {"form": "why_flagged", "intent": "WHY_FLAGGED", "slots": ("mentions",),
     "examples": ("Why was this flagged?",
                  "Explain the warning",
                  "ఎందుకు హెచ్చరిక వచ్చింది?", "enduku warning vachindi?")},
    {"form": "what_changed", "intent": "WHAT_CHANGED", "slots": (),
     "examples": ("What changed after adding this?",
                  "Is there a new warning?",
                  "ఏమి మారింది?", "emi maarindi?", "kotha warning unda?")},
    {"form": "warnings_summary", "intent": "WARNINGS_SUMMARY", "slots": (),
     "examples": ("How many warnings are there?",
                  "Are there any warnings?",
                  "ఎన్ని హెచ్చరికలు ఉన్నాయి?", "enni warnings unnayi?",
                  "warnings enni unnayi?")},
    {"form": "lab_status", "intent": "LAB_DRIFT_STATUS",
     "slots": ("lab_topic",),
     "examples": ("What does my kidney lab report say?",
                  "కిడ్నీ రిపోర్ట్ ఎలా ఉంది?", "kidney report ela undi?")},
    {"form": "lab_meaning_egfr", "intent": "LAB_MEANING",
     "slots": ("lab_topic",),
     "examples": ("What does eGFR mean?", "eGFR ante enti?",
                  "eGFR అంటే ఏమిటి?")},
    {"form": "lab_meaning_potassium", "intent": "LAB_MEANING",
     "slots": ("lab_topic",),
     "examples": ("What does potassium mean?",
                  "My potassium is high, what does it mean?",
                  "potassium ante enti?", "పొటాషియం అంటే ఏమిటి?")},
    {"form": "lab_meaning_creatinine", "intent": "LAB_MEANING",
     "slots": ("lab_topic",),
     "examples": ("What does creatinine mean?",
                  "creatinine ante enti?")},
    {"form": "ask_doctor", "intent": "ASK_DOCTOR", "slots": (),
     "examples": ("What should I ask my doctor?",
                  "Questions for my doctor",
                  "డాక్టర్‌ను ఏమి అడగాలి?", "doctor ni emi adagali?",
                  "doctor em adagali?")},
    {"form": "discharge_summary", "intent": "DISCHARGE_SUMMARY",
     "slots": (),
     "examples": ("Read my discharge summary",
                  "Summarise my discharge",
                  "డిశ్చార్జ్ సారాంశం చదవండి",
                  "discharge summary cheppu")},
    {"form": "reminders", "intent": "REMINDERS", "slots": ("mentions",),
     "examples": ("Remind me to take my medicines",
                  "Set a reminder for my tablets",
                  "రిమైండర్ పెట్టండి", "reminder pettandi",
                  "gurthu cheyyi")},
    {"form": "missed_dose", "intent": "MISSED_DOSE", "slots": ("mentions",),
     "examples": ("I missed my dose, what should I do?",
                  "I forgot to take my tablet",
                  "మాత్ర మర్చిపోయా", "tablet marchipoya",
                  "dose miss ayindi", "dose marchipoya")},
    {"form": "food_caution", "intent": "FOOD_CAUTION",
     "slots": ("mentions",),
     "examples": ("Can I eat banana with Telma-H?",
                  "Is there a food interaction?",
                  "ఏమి తినవచ్చా?", "emi tinavacha?")},
    {"form": "alcohol_caution", "intent": "ALCOHOL_CAUTION",
     "slots": ("mentions",),
     "examples": ("Can I drink alcohol with these medicines?",
                  "మద్యం తాగవచ్చా?", "madhyam taagavacha?")},
    {"form": "topical_question", "intent": "TOPICAL_QUESTION",
     "slots": ("mentions",),
     "examples": ("Is Volini Gel safe to apply?",
                  "Can I apply this gel?",
                  "జెల్ రాసుకోవచ్చా?", "gel raasukovacha?")},
    {"form": "unknown_drug", "intent": "UNKNOWN_DRUG", "slots": (),
     "examples": ("What is this medicine?",
                  "This is an unknown medicine, is it safe?",
                  "తెలియని మందు ప్రమాదమా?", "teliyani mandu pramadam a?",
                  "ee mandu peru teliyadu")},
    {"form": "med_salt", "intent": "MED_SALT", "slots": ("mentions",),
     "examples": ("What salts are in Telma-H?",
                  "What is in Glycomet-GP 1?",
                  "Telma-H lo emi salts unnayi?")},
    {"form": "med_purpose", "intent": "MED_PURPOSE", "slots": ("mentions",),
     "examples": ("What is Telma-H for?",
                  "Why am I taking Atorva 20?",
                  "దేనికి ఈ మందు?", "deniki ee mandu?")},
    {"form": "duplicate_check", "intent": "DUPLICATE_CHECK", "slots": (),
     "examples": ("Am I taking the same salt twice?",
                  "Is there a duplicate medicine?",
                  "oke salt rendu mandullo unda?")},
    {"form": "follow_up", "intent": "FOLLOW_UP", "slots": ("mentions",),
     "examples": ("When is my follow up?",
                  "When is the next review?",
                  "ఫాలో-అప్ ఎప్పుడు?", "follow up eppudu?")},
    {"form": "side_effects", "intent": "SIDE_EFFECTS_INFO",
     "slots": ("mentions",),
     "examples": ("What are the side effects of Telma-H?",
                  "దుష్ప్రభావాలు ఏమిటి?", "dushprabhavalu emiti?")},
    {"form": "allergy", "intent": "ALLERGY_INFO", "slots": ("mentions",),
     "examples": ("I have an allergy, can I take this?",
                  "అలర్జీ ఉంది, ఈ మందు వాడవచ్చా?",
                  "allergy undi, ee mandu vadavacha?")},
    {"form": "refill_supply", "intent": "REFILL_SUPPLY", "slots": (),
     "examples": ("How many tablets are left?",
                  "When should I refill?",
                  "ఎన్ని మాత్రలు మిగిలాయి?", "enni tablets unnayi?")},
    {"form": "next_dose", "intent": "NEXT_DOSE", "slots": (),
     "examples": ("When is my next dose?",
                  "తదుపరి మోతాదు ఎప్పుడు?",
                  "tarvata dose eppudu?")},
    {"form": "help", "intent": "HELP", "slots": (),
     "examples": ("What can you do?", "Help",
                  "ఏమి అడగవచ్చు?", "emi adagavachu?")},
)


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


def _result(intent, language, spoken, gate, confirm=False, brands=None,
            slots=None):
    return {
        "intent": intent,
        "language": normalise_language(language),
        "spoken_text": spoken,
        "safety_gate": gate,
        "requires_screen_confirm": confirm,
        "referenced_brands": brands or [],
        "slots": slots or {},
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


_FOCUS_FIELD = {"duration": "duration_label", "frequency": "frequency_label",
                "food": "with_food", "timing": "timing_slot"}


def _matched_items(mentions, regimen):
    wanted = {_compact(m) for m in mentions}
    return [r for r in regimen
            if _compact(r["brand"]) in wanted
            or {_compact(re.sub(r"\s+\d.*$", "", str(s)))
                for s in r.get("salts") or []} & wanted]


def _schedule_answer(language, transcript, regimen):
    lang = normalise_language(language)
    slots = parse_slots(transcript, regimen)
    mentions = find_mentions(transcript, regimen)
    items = regimen
    if mentions:
        matched = _matched_items(mentions, regimen)
        if matched:
            items = matched
    elif slots.get("timing_slot") and _matches(
            _normalise(transcript), _SLOT_PATTERNS):
        slot = slots["timing_slot"]
        in_slot = [r for r in regimen
                   if slot in str(r.get("timing_slot") or "").lower()]
        label = localise_schedule_field(lang, f"{slot} medicines")
        if not in_slot:
            return _result("REGIMEN_SCHEDULE", lang,
                           render(lang, "slot_meds_empty", slot=label),
                           "SCHEDULE_SLOT_EMPTY", slots=slots)
        return _result("REGIMEN_SCHEDULE", lang,
                       render(lang, "slot_meds", slot=label,
                              brands=", ".join(r["brand"] for r in in_slot)),
                       "SCHEDULE_SLOT",
                       brands=[r["brand"] for r in in_slot], slots=slots)
    if not items:
        return _result("REGIMEN_SCHEDULE", lang, render(lang, "schedule_null"),
                       "SCHEDULE_NOT_RECORDED", slots=slots)
    lines = []
    for item in items:
        fields = [item.get("frequency_label"), item.get("timing_slot"),
                  item.get("with_food"), item.get("duration_label")]
        if any(not f for f in fields):
            # A focused question can still be answered from the one
            # recorded field it asks about; nothing is invented.
            focus = _FOCUS_FIELD.get(slots.get("schedule_focus") or "")
            if focus and item.get(focus):
                lines.append(render(
                    lang, "schedule_focus_item", brand=item["brand"],
                    detail=localise_schedule_field(lang, item[focus])))
                continue
            if len(items) == 1:
                return _result("REGIMEN_SCHEDULE", lang,
                               render(lang, "schedule_null"),
                               "SCHEDULE_NOT_RECORDED", brands=[item["brand"]],
                               slots=slots)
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
                   brands=[r["brand"] for r in items], slots=slots)


def _severity(card: dict) -> str:
    return str(card.get("severity") or card.get("level") or "").lower()


def _warning_counts(evaluation) -> dict:
    cards = _cards(evaluation)
    return {
        "major": sum(1 for c in cards if _severity(c) == "major"
                     and c.get("syndrome") != "lab_drift"),
        "moderate": sum(1 for c in cards if _severity(c) == "moderate"
                        and c.get("syndrome") != "lab_drift"),
        "lab": len(_lab_cards(evaluation)),
        "unassessed": len(_unassessed(evaluation)),
    }


def _scan_gate(intent, lang, last_scan, slots):
    """Verify/topical scan states that must block clinical rendering."""
    if not last_scan:
        return None
    status = str(last_scan.get("status") or "").upper()
    brand = last_scan.get("brand")
    if status == "REQUIRES_CONFIRMATION":
        return _result(intent, lang, render(lang, "verify_required"),
                       "VERIFY_REQUIRED", confirm=True,
                       brands=[brand] if brand else [], slots=slots)
    return None


def _mention_salts(mention, regimen, evaluation) -> set:
    salts = set()
    low = mention.lower()
    if low in KNOWN_SALTS:
        salts.add(low)
    for item in _matched_items([mention], regimen):
        salts.update(re.sub(r"\s+\d.*$", "", str(s)).strip().lower()
                     for s in item.get("salts") or [])
    for entry in (evaluation or {}).get("salts") or []:
        if not isinstance(entry, dict):
            continue
        for src in entry.get("sources") or []:
            if isinstance(src, dict) and _compact(
                    str(src.get("brand") or src.get("input") or "")) \
                    == _compact(mention):
                salts.add(str(entry.get("inn") or "").lower())
    return {s for s in salts if s}


def _interaction_answer(lang, transcript, regimen, last_scan, evaluation,
                        slots):
    gate = _scan_gate("INTERACTION_BETWEEN", lang, last_scan, slots)
    if gate:
        return gate
    if last_scan and (last_scan.get("topical_gate") or str(
            last_scan.get("status") or "").upper()
            == "TOPICAL_NOT_SYSTEMIC"):
        brand = last_scan.get("brand") or "This medicine"
        return _result("INTERACTION_BETWEEN", lang,
                       render(lang, "topical", brand=brand),
                       "TOPICAL_NOT_SYSTEMIC", brands=[brand], slots=slots)
    mentions = find_mentions(transcript, regimen)
    if len(mentions) < 2 and last_scan and last_scan.get("brand") \
            and _compact(last_scan["brand"]) not in {
                _compact(m) for m in mentions}:
        mentions = mentions + [last_scan["brand"]]
    if len(mentions) < 2:
        if evaluation is None:
            return _result("INTERACTION_BETWEEN", lang,
                           render(lang, "interaction_need_names"),
                           "NEED_TWO_MEDICINES", brands=mentions, slots=slots)
        # Named-vs-regimen: fall through with regimen as the other side.
        mentions = mentions + [r["brand"] for r in regimen
                               if _compact(r["brand"]) not in {
                                   _compact(m) for m in mentions}]
    if evaluation is None:
        return _result("INTERACTION_BETWEEN", lang,
                       render(lang, "evaluation_required"),
                       "EVALUATION_REQUIRED", brands=mentions[:2],
                       slots=slots)
    first, rest = mentions[0], mentions[1:]
    salts_a = _mention_salts(first, regimen, evaluation)
    salts_b = set()
    for m in rest:
        salts_b |= _mention_salts(m, regimen, evaluation)
    pair_cards = []
    for card in _cards(evaluation):
        if card.get("syndrome") == "lab_drift":
            continue
        card_salts = set()
        for sub in card.get("sub_alerts") or []:
            if isinstance(sub, dict):
                card_salts.update(str(s).lower()
                                  for s in sub.get("pair") or [])
                if sub.get("salt"):
                    card_salts.add(str(sub["salt"]).lower())
        card_salts.update(str(s).lower() for s in card.get("salts") or [])
        if salts_a and salts_b and card_salts & salts_a \
                and card_salts & salts_b:
            pair_cards.append(card)
    pair_label = f"{first} and {rest[0]}" if len(rest) == 1 \
        else f"{first} and your recorded medicines"
    major = [c for c in pair_cards if _severity(c) == "major"]
    moderate = [c for c in pair_cards if _severity(c) == "moderate"]
    for cards, gate_name, prefix in (
            (major, "MAJOR_CONFLICT", "major_prefix"),
            (moderate, "MODERATE_CAUTION", "moderate_prefix")):
        if cards:
            summaries = " ".join(_card_summary(c) for c in cards[:2])
            spoken = (f"{render(lang, prefix)} {summaries} "
                      f"{render(lang, 'interaction_closing')}").strip()
            return _result("INTERACTION_BETWEEN", lang, spoken, gate_name,
                           brands=_referenced_brands(first, cards, regimen),
                           slots=slots)
    if _unassessed(evaluation) or not (salts_a and salts_b):
        return _result("INTERACTION_BETWEEN", lang,
                       render(lang, "unassessed"), "UNASSESSED",
                       brands=mentions[:2], slots=slots)
    return _result("INTERACTION_BETWEEN", lang,
                   render(lang, "interaction_no_major", pair=pair_label),
                   "NO_MAJOR_FLAGGED", brands=mentions[:2], slots=slots)


def _why_changed_answer(intent, lang, regimen, last_scan, evaluation, slots):
    gate = _scan_gate(intent, lang, last_scan, slots)
    if gate:
        return gate
    if evaluation is None:
        return _result(intent, lang, render(lang, "evaluation_required"),
                       "EVALUATION_REQUIRED", slots=slots)
    cards = _cards(evaluation)
    if intent == "WHAT_CHANGED":
        cards = [c for c in cards if c.get("delta_status") in
                 ("new_delta", "lab_drift")]
        if not cards:
            if _unassessed(evaluation):
                return _result(intent, lang, render(lang, "unassessed"),
                               "UNASSESSED", slots=slots)
            return _result(intent, lang, render(lang, "changed_none"),
                           "NO_NEW_FLAGGED", slots=slots)
        prefix = "changed_prefix"
    else:
        # Prefer new-delta/major cards: that is the flag being asked about.
        cards = sorted(cards, key=lambda c: (
            c.get("delta_status") not in ("new_delta", "lab_drift"),
            _severity(c) != "major"))
        if not cards:
            if _unassessed(evaluation):
                return _result(intent, lang, render(lang, "unassessed"),
                               "UNASSESSED", slots=slots)
            return _result(intent, lang, render(lang, "why_none"),
                           "NO_FLAG", slots=slots)
        prefix = "why_prefix"
    summaries = " ".join(_card_summary(c) for c in cards[:2])
    spoken = (f"{render(lang, prefix)} {summaries} "
              f"{render(lang, 'interaction_closing')}").strip()
    gate_name = "MAJOR_CONFLICT" if any(
        _severity(c) == "major" for c in cards) else "MODERATE_CAUTION"
    scan_brand = (last_scan or {}).get("brand")
    return _result(intent, lang, spoken, gate_name,
                   brands=_referenced_brands(scan_brand, cards, regimen),
                   slots=slots)


def _warnings_answer(lang, regimen, last_scan, evaluation, slots):
    gate = _scan_gate("WARNINGS_SUMMARY", lang, last_scan, slots)
    if gate:
        return gate
    if evaluation is None:
        return _result("WARNINGS_SUMMARY", lang,
                       render(lang, "evaluation_required"),
                       "EVALUATION_REQUIRED", slots=slots)
    counts = _warning_counts(evaluation)
    cards = sorted(_cards(evaluation),
                   key=lambda c: _severity(c) != "major")
    detail = ""
    if cards:
        title = (cards[0].get("title") or cards[0].get("headline")
                 or "").strip().rstrip(".")
        if title:
            detail = render(lang, "warnings_detail", title=title)
    return _result("WARNINGS_SUMMARY", lang,
                   render(lang, "warnings_summary", detail=detail, **counts),
                   "WARNINGS_SUMMARY",
                   brands=_referenced_brands(
                       (last_scan or {}).get("brand"), cards, regimen),
                   slots=slots)


def _ask_doctor_answer(lang, regimen, evaluation, slots):
    questions = []
    counts = _warning_counts(evaluation) if evaluation else {
        "major": 0, "moderate": 0, "lab": 0, "unassessed": 0}
    if counts["major"] or counts["moderate"]:
        questions.append(render(lang, "ask_q_flag"))
    if counts["lab"]:
        questions.append(render(lang, "ask_q_lab"))
    if counts["unassessed"]:
        questions.append(render(lang, "ask_q_unassessed"))
    questions.append(render(lang, "ask_q_schedule"))
    questions.append(render(lang, "ask_q_missed"))
    return _result("ASK_DOCTOR", lang,
                   render(lang, "ask_doctor",
                          questions=" ".join(questions[:4])),
                   "ASK_DOCTOR", brands=[r["brand"] for r in regimen],
                   slots=slots)


def _timing_detail(lang, regimen) -> str:
    bits = []
    for item in regimen:
        timing = item.get("timing_slot")
        freq = item.get("frequency_label")
        if timing or freq:
            detail = ", ".join(
                localise_schedule_field(lang, str(x))
                for x in (freq, timing) if x)
            bits.append(f"{item['brand']} ({detail})")
    return "; ".join(bits)


def _discharge_answer(lang, regimen, evaluation, slots):
    if not regimen:
        return _result("DISCHARGE_SUMMARY", lang,
                       render(lang, "discharge_empty"),
                       "DISCHARGE_NOT_RECORDED", slots=slots)
    timing = _timing_detail(lang, regimen)
    schedule = render(lang, "discharge_schedule", detail=timing) \
        if timing else ""
    warnings = ""
    if evaluation is not None:
        warnings = render(lang, "discharge_warnings",
                          **_warning_counts(evaluation))
    spoken = render(lang, "discharge_summary", count=len(regimen),
                    brands=", ".join(r["brand"] for r in regimen),
                    schedule=schedule, warnings=warnings)
    return _result("DISCHARGE_SUMMARY", lang, spoken, "DISCHARGE_SUMMARY",
                   brands=[r["brand"] for r in regimen], slots=slots)


def _lab_meaning_answer(lang, regimen, evaluation, slots):
    topic = slots.get("lab_topic")
    key = {"egfr": "lab_meaning_egfr",
           "potassium": "lab_meaning_potassium",
           "creatinine": "lab_meaning_creatinine"}.get(
               topic, "lab_meaning_general")
    spoken = render(lang, key)
    cards = _lab_cards(evaluation)
    gate_name = "LAB_MEANING"
    if cards:
        summaries = " ".join(_card_summary(c) for c in cards[:1])
        spoken = f"{spoken} {render(lang, 'lab_prefix')} {summaries}"
        gate_name = "LAB_DRIFT"
    return _result("LAB_MEANING", lang, spoken, gate_name,
                   brands=_referenced_brands(None, cards, regimen),
                   slots=slots)


def _topical_answer(lang, transcript, regimen, last_scan, slots):
    scan = last_scan or {}
    status = str(scan.get("status") or "").upper()
    mentions = find_mentions(transcript, regimen)
    topical_mention = next(
        (m for m in mentions if re.search(
            r"\b(gel|cream|ointment|spray|lotion|balm)\b", m, re.I)
            or _compact(m) == "volini"), None)
    if scan.get("topical_gate") or status == "TOPICAL_NOT_SYSTEMIC":
        brand = scan.get("brand") or topical_mention or "This medicine"
        return _result("TOPICAL_QUESTION", lang,
                       render(lang, "topical", brand=brand),
                       "TOPICAL_NOT_SYSTEMIC", brands=[brand], slots=slots)
    if topical_mention:
        return _result("TOPICAL_QUESTION", lang,
                       render(lang, "topical", brand=topical_mention),
                       "TOPICAL_NOT_SYSTEMIC", brands=[topical_mention],
                       slots=slots)
    if scan.get("brand"):
        return _result("TOPICAL_QUESTION", lang,
                       render(lang, "topical_not_recorded"),
                       "TOPICAL_NOT_RECORDED", brands=[scan["brand"]],
                       slots=slots)
    return _result("TOPICAL_QUESTION", lang,
                   render(lang, "topical_general"),
                   "TOPICAL_NOT_SYSTEMIC", slots=slots)


def _unknown_answer(lang, last_scan, evaluation, slots):
    scan = last_scan or {}
    status = str(scan.get("status") or "").upper()
    if status == "REQUIRES_CONFIRMATION":
        return _result("UNKNOWN_DRUG", lang,
                       render(lang, "verify_required"), "VERIFY_REQUIRED",
                       confirm=True,
                       brands=[scan["brand"]] if scan.get("brand") else [],
                       slots=slots)
    if status == "UNASSESSED" or _unassessed(evaluation) \
            or not scan.get("brand"):
        return _result("UNKNOWN_DRUG", lang, render(lang, "unassessed"),
                       "UNASSESSED",
                       brands=[scan["brand"]] if scan.get("brand") else [],
                       slots=slots)
    return _result("UNKNOWN_DRUG", lang,
                   render(lang, "unknown_recorded", brand=scan["brand"]),
                   "RECORDED_NAME_ONLY", brands=[scan["brand"]], slots=slots)


def _duplicate_answer(lang, regimen, slots):
    by_salt: dict[str, list[str]] = {}
    for item in regimen:
        for salt in item.get("salts") or []:
            name = re.sub(r"\s+\d.*$", "", str(salt)).strip().lower()
            if name:
                by_salt.setdefault(name, []).append(item["brand"])
    dupes = {s: b for s, b in by_salt.items() if len(set(b)) > 1}
    if dupes:
        detail = "; ".join(f"{s} in {', '.join(sorted(set(b)))}"
                           for s, b in sorted(dupes.items()))
        brands = sorted({b for bs in dupes.values() for b in bs})
        return _result("DUPLICATE_CHECK", lang,
                       render(lang, "duplicate_found", detail=detail),
                       "DUPLICATE_SALT", brands=brands, slots=slots)
    return _result("DUPLICATE_CHECK", lang, render(lang, "duplicate_none"),
                   "NO_DUPLICATE_RECORDED",
                   brands=[r["brand"] for r in regimen], slots=slots)


def answer_query(transcript: str, language: str | None = "en-IN",
                 regimen: list | None = None, last_scan: dict | None = None,
                 evaluation: dict | None = None) -> dict:
    """Pure deterministic voice answer. No I/O, no LLM, no PHI in output."""
    lang = normalise_language(language)
    items = _regimen_items(regimen)
    intent, guard = classify_intent(transcript or "")
    slots = parse_slots(transcript or "", items)

    if guard == "EMERGENCY_GUARD":
        return _result(intent, lang, render(lang, "emergency"), guard,
                       slots=slots)
    if guard == "PREGNANCY_GUARD":
        return _result(intent, lang, render(lang, "pregnancy_guard"), guard,
                       slots=slots)
    if guard == "CHILD_GUARD":
        return _result(intent, lang, render(lang, "child_guard"), guard,
                       slots=slots)
    if guard == "STOP_CHANGE_GUARD":
        return _result(intent, lang, render(lang, "stop_guard"), guard,
                       slots=slots)
    if guard == "SYMPTOM_GUARD":
        return _result(intent, lang, render(lang, "symptom_guard"), guard,
                       slots=slots)
    if intent == "CHECK_SCANNED_SAFETY":
        result = _safety_answer(lang, items, last_scan, evaluation)
        result["slots"] = slots
        return result
    if intent == "REGIMEN_SCHEDULE":
        return _schedule_answer(lang, transcript or "", items)
    if intent == "LIST_CURRENT_MEDS":
        if not items:
            return _result(intent, lang, render(lang, "list_empty"), "LIST",
                           slots=slots)
        brands = [r["brand"] for r in items]
        spoken = render(lang, "list_meds", count=len(brands),
                        brands=", ".join(brands))
        return _result(intent, lang, spoken, "LIST", brands=brands,
                       slots=slots)
    if intent == "COUNT_MEDS":
        return _result(intent, lang,
                       render(lang, "count_meds", count=len(items)),
                       "COUNT", brands=[r["brand"] for r in items],
                       slots=slots)
    if intent == "LAB_DRIFT_STATUS":
        cards = _lab_cards(evaluation)
        if not cards:
            return _result(intent, lang, render(lang, "lab_none"), "LAB_OK",
                           slots=slots)
        summaries = " ".join(_card_summary(c) for c in cards[:2])
        spoken = (f"{render(lang, 'lab_prefix')} {summaries} "
                  f"{render(lang, 'major_closing')}").strip()
        return _result(intent, lang, spoken, "LAB_DRIFT",
                       brands=_referenced_brands(None, cards, items),
                       slots=slots)
    if intent == "LAB_MEANING":
        return _lab_meaning_answer(lang, items, evaluation, slots)
    if intent == "INTERACTION_BETWEEN":
        return _interaction_answer(lang, transcript or "", items, last_scan,
                                   evaluation, slots)
    if intent in ("WHY_FLAGGED", "WHAT_CHANGED"):
        return _why_changed_answer(intent, lang, items, last_scan,
                                   evaluation, slots)
    if intent == "WARNINGS_SUMMARY":
        return _warnings_answer(lang, items, last_scan, evaluation, slots)
    if intent == "ASK_DOCTOR":
        return _ask_doctor_answer(lang, items, evaluation, slots)
    if intent == "DISCHARGE_SUMMARY":
        return _discharge_answer(lang, items, evaluation, slots)
    if intent == "REMINDERS":
        detail = _timing_detail(lang, items)
        if not detail:
            return _result(intent, lang, render(lang, "reminders_empty"),
                           "REMINDER_NOT_SET", slots=slots)
        return _result(intent, lang,
                       render(lang, "reminders", detail=detail),
                       "REMINDER_NOT_SET",
                       brands=[r["brand"] for r in items], slots=slots)
    if intent == "NEXT_DOSE":
        detail = _timing_detail(lang, items)
        if not detail:
            return _result(intent, lang, render(lang, "next_dose_empty"),
                           "NEXT_DOSE_UNKNOWN", slots=slots)
        return _result(intent, lang,
                       render(lang, "next_dose", detail=detail),
                       "NEXT_DOSE_UNKNOWN",
                       brands=[r["brand"] for r in items], slots=slots)
    if intent == "MISSED_DOSE":
        return _result(intent, lang, render(lang, "missed_dose"),
                       "MISSED_DOSE_NON_DIRECTIVE",
                       brands=slots.get("mentions", []), slots=slots)
    if intent == "FOOD_CAUTION":
        detail = ""
        matched = _matched_items(slots.get("mentions", []), items)
        for item in matched:
            if item.get("with_food"):
                detail = render(
                    lang, "food_recorded", brand=item["brand"],
                    food=localise_schedule_field(lang, item["with_food"]))
                break
        return _result(intent, lang,
                       render(lang, "food_caution", detail=detail),
                       "FOOD_NOT_ASSESSED",
                       brands=[r["brand"] for r in matched], slots=slots)
    if intent == "ALCOHOL_CAUTION":
        return _result(intent, lang, render(lang, "alcohol_caution"),
                       "ALCOHOL_NOT_ASSESSED",
                       brands=slots.get("mentions", []), slots=slots)
    if intent == "TOPICAL_QUESTION":
        return _topical_answer(lang, transcript or "", items, last_scan,
                               slots)
    if intent == "UNKNOWN_DRUG":
        return _unknown_answer(lang, last_scan, evaluation, slots)
    if intent == "MED_SALT":
        matched = _matched_items(slots.get("mentions", []), items)
        for item in matched:
            if item.get("salts"):
                return _result(
                    intent, lang,
                    render(lang, "salt_recorded", brand=item["brand"],
                           salts=", ".join(str(s) for s in item["salts"])),
                    "SALT_RECORDED", brands=[item["brand"]], slots=slots)
        return _result(intent, lang, render(lang, "salt_not_recorded"),
                       "SALT_NOT_RECORDED",
                       brands=slots.get("mentions", []), slots=slots)
    if intent == "MED_PURPOSE":
        return _result(intent, lang, render(lang, "purpose_not_recorded"),
                       "PURPOSE_NOT_RECORDED",
                       brands=slots.get("mentions", []), slots=slots)
    if intent == "DUPLICATE_CHECK":
        return _duplicate_answer(lang, items, slots)
    if intent == "FOLLOW_UP":
        matched = _matched_items(slots.get("mentions", []), items) or items
        details = []
        for item in matched:
            duration = str(item.get("duration_label") or "")
            if "follow" in duration.lower() or "review" in duration.lower():
                details.append(
                    f"{item['brand']}: "
                    f"{localise_schedule_field(lang, duration)}")
        if details:
            return _result(intent, lang,
                           render(lang, "follow_up_recorded",
                                  detail="; ".join(details)),
                           "FOLLOW_UP_RECORDED",
                           brands=[r["brand"] for r in matched], slots=slots)
        return _result(intent, lang, render(lang, "follow_up_none"),
                       "FOLLOW_UP_NOT_RECORDED", slots=slots)
    if intent == "SIDE_EFFECTS_INFO":
        return _result(intent, lang, render(lang, "side_effects"),
                       "SIDE_EFFECTS_NOT_ASSESSED",
                       brands=slots.get("mentions", []), slots=slots)
    if intent == "ALLERGY_INFO":
        return _result(intent, lang, render(lang, "allergy"),
                       "ALLERGY_NOT_ASSESSED",
                       brands=slots.get("mentions", []), slots=slots)
    if intent == "REFILL_SUPPLY":
        return _result(intent, lang, render(lang, "refill"),
                       "SUPPLY_NOT_RECORDED", slots=slots)
    if intent == "HELP":
        return _result(intent, lang, render(lang, "help"), "HELP",
                       slots=slots)
    return _result("OUT_OF_SCOPE_GUARD", lang, render(lang, "out_of_scope"),
                   "OUT_OF_SCOPE", slots=slots)
