"""Locked spoken templates (en-IN / te-IN) for the deterministic voice core.

Templates never contain patient name, age, ward or IDs. Major warnings end
with the non-directive closing from the architecture doc. Telugu strings are
short spoken sentences in proper Telugu script.
"""
from __future__ import annotations

TEMPLATES: dict[str, dict[str, str]] = {
    "en-IN": {
        "major_closing": "Do not start this medicine before speaking with your doctor or pharmacist.",
        "major_prefix": "High-risk warning found.",
        "moderate_prefix": "A caution was flagged.",
        "no_scan": "Please scan or select a medicine strip first.",
        "verify_required": "Please confirm on screen which exact strip you scanned before I check interactions.",
        "topical": "{brand} is a topical gel rather than an oral tablet, so it was not assessed as a systemic interaction against your current tablets. If you are unsure, please ask your doctor or pharmacist.",
        "unassessed": "This medicine is not in our verified database, so I cannot confirm whether it is safe. Please check with your doctor or pharmacist.",
        "no_major": "No major interaction was flagged against your recorded baseline. Please still confirm any new medicine with your doctor or pharmacist.",
        "schedule_null": "That schedule detail is not recorded on your discharge sheet. Please confirm with your doctor or pharmacist.",
        "schedule_item": "{brand}: {frequency}, {timing}, {food}. Duration: {duration}.",
        "schedule_all_prefix": "Your recorded schedule is as follows.",
        "list_meds": "You have {count} recorded hospital medicines: {brands}.",
        "list_empty": "No medicines are recorded in your current regimen.",
        "lab_none": "No lab-drift warning is active on your recorded labs.",
        "lab_prefix": "Lab warning found.",
        "stop_guard": "I cannot advise stopping or changing any medicine. Please do not stop or change any medicine without consulting your doctor.",
        "symptom_guard": "I cannot diagnose symptoms. I can only read your recorded medication schedule and flag documented interactions. Please contact your doctor, and seek urgent care if symptoms are severe.",
        "emergency": "This could be an emergency. Please seek urgent medical care now, or call your local emergency number. Do not wait for a medicine check.",
        "pregnancy_guard": "Pregnancy changes medicine safety, and this system does not assess pregnancy. Please speak with your doctor or pharmacist before taking any new medicine.",
        "child_guard": "Children need weight-based dosing decided by a clinician, and this system does not assess child doses. Please speak with your doctor or pharmacist.",
        "moderate_count": "Also, {count} caution warning was flagged.",
        "unassessed_count": "Also, {count} combination could not be assessed, which is not evidence of safety.",
        "labs_on_screen": "This is based on the labs shown on screen.",
        "out_of_scope": "I can only read your recorded medication schedule and flag documented interactions. Please do not stop or change any medicine without consulting your doctor.",
    },
    "te-IN": {
        "major_closing": "మీ డాక్టర్ లేదా ఫార్మసిస్ట్‌తో మాట్లాడకుండా ఈ మందు మొదలు పెట్టవద్దు.",
        "major_prefix": "అధిక ప్రమాద హెచ్చరిక కనిపించింది.",
        "moderate_prefix": "ఒక జాగ్రత్త హెచ్చరిక కనిపించింది.",
        "no_scan": "దయచేసి ముందు ఒక మందు స్ట్రిప్‌ను స్కాన్ చేయండి లేదా ఎంచుకోండి.",
        "verify_required": "మీరు స్కాన్ చేసిన స్ట్రిప్ ఏదో తెరపై ముందు నిర్ధారించండి. తర్వాతే నేను పరస్పర చర్యలు తనిఖీ చేస్తాను.",
        "topical": "{brand} నోటి ద్వారా వేసుకునే మాత్ర కాదు, పైకి రాసుకునే జెల్. అందుకే మీ ప్రస్తుత మాత్రలతో శరీరం లోపలి పరస్పర చర్యగా దీన్ని లెక్కించలేదు. సందేహం ఉంటే డాక్టర్ లేదా ఫార్మసిస్ట్‌ను అడగండి.",
        "unassessed": "ఈ మందు మా ధృవీకరించిన డేటాబేస్‌లో లేదు. అందుకే ఇది సురక్షితమని నేను చెప్పలేను. దయచేసి మీ డాక్టర్ లేదా ఫార్మసిస్ట్‌తో తనిఖీ చేయండి.",
        "no_major": "మీ నమోదైన మందులతో పెద్ద పరస్పర చర్య ఏదీ కనిపించలేదు. అయినా కొత్త మందు ఏదైనా డాక్టర్ లేదా ఫార్మసిస్ట్‌తో నిర్ధారించుకోండి.",
        "schedule_null": "ఆ షెడ్యూల్ వివరం మీ డిశ్చార్జ్ షీట్‌లో నమోదు కాలేదు. దయచేసి మీ డాక్టర్ లేదా ఫార్మసిస్ట్‌తో నిర్ధారించుకోండి.",
        "schedule_item": "{brand}: {frequency}, {timing}, {food}. కాలం: {duration}.",
        "schedule_all_prefix": "మీ నమోదైన షెడ్యూల్ ఇది.",
        "list_meds": "మీకు {count} నమోదైన ఆసుపత్రి మందులు ఉన్నాయి: {brands}.",
        "list_empty": "మీ ప్రస్తుత మందుల జాబితాలో ఏ మందూ నమోదు కాలేదు.",
        "lab_none": "మీ నమోదైన ల్యాబ్ విలువలపై ల్యాబ్ హెచ్చరిక ఏదీ లేదు.",
        "lab_prefix": "ల్యాబ్ హెచ్చరిక కనిపించింది.",
        "stop_guard": "ఏ మందు ఆపాలో లేదా మార్చాలో నేను సలహా ఇవ్వలేను. డాక్టర్‌ను సంప్రదించకుండా ఏ మందూ ఆపవద్దు, మార్చవద్దు.",
        "symptom_guard": "లక్షణాలను నేను నిర్ధారించలేను. మీ నమోదైన మందుల షెడ్యూల్ చదవడం, నమోదైన పరస్పర చర్యలు చెప్పడం మాత్రమే నేను చేయగలను. దయచేసి మీ డాక్టర్‌ను సంప్రదించండి. లక్షణాలు తీవ్రంగా ఉంటే వెంటనే వైద్య సహాయం తీసుకోండి.",
        "emergency": "ఇది అత్యవసర పరిస్థితి కావచ్చు. దయచేసి వెంటనే అత్యవసర వైద్య సహాయం తీసుకోండి లేదా స్థానిక అత్యవసర నంబర్‌కు కాల్ చేయండి. మందు తనిఖీ కోసం వేచి ఉండవద్దు.",
        "pregnancy_guard": "గర్భధారణలో మందుల భద్రత మారుతుంది, ఈ వ్యవస్థ గర్భధారణను అంచనా వేయదు. కొత్త మందు తీసుకునే ముందు దయచేసి డాక్టర్ లేదా ఫార్మసిస్ట్‌తో మాట్లాడండి.",
        "child_guard": "పిల్లలకు బరువు ఆధారంగా మోతాదు వైద్యుడే నిర్ణయించాలి, ఈ వ్యవస్థ పిల్లల మోతాదులను అంచనా వేయదు. దయచేసి డాక్టర్ లేదా ఫార్మసిస్ట్‌తో మాట్లాడండి.",
        "moderate_count": "అలాగే, {count} జాగ్రత్త హెచ్చరిక కనిపించింది.",
        "unassessed_count": "అలాగే, {count} కలయికను అంచనా వేయలేకపోయాము, అది భద్రతకు సాక్ష్యం కాదు.",
        "labs_on_screen": "ఇది తెరపై చూపిన ల్యాబ్ విలువల ఆధారంగా.",
        "out_of_scope": "మీ నమోదైన మందుల షెడ్యూల్ చదవడం, నమోదైన పరస్పర చర్యలు చెప్పడం మాత్రమే నేను చేయగలను. డాక్టర్‌ను సంప్రదించకుండా ఏ మందూ ఆపవద్దు, మార్చవద్దు.",
    },
}

# Spoken schedule field translations for te-IN (demo schedule vocabulary).
SCHEDULE_FIELD_TE = {
    "once daily": "రోజుకు ఒకసారి",
    "twice daily": "రోజుకు రెండుసార్లు",
    "three times daily": "రోజుకు మూడుసార్లు",
    "morning": "ఉదయం",
    "night": "రాత్రి",
    "evening": "సాయంత్రం",
    "afternoon": "మధ్యాహ్నం",
    "with or without food": "ఆహారంతో లేదా ఆహారం లేకుండా",
    "with breakfast": "అల్పాహారంతో",
    "after food": "ఆహారం తర్వాత",
    "before food": "ఆహారానికి ముందు",
    "ongoing chronic — review at next follow-up": "కొనసాగించాలి, తదుపరి ఫాలో-అప్‌లో సమీక్ష",
}


def normalise_language(language: str | None) -> str:
    if language and language.lower().startswith("te"):
        return "te-IN"
    return "en-IN"


def render(language: str, key: str, **kwargs) -> str:
    lang = normalise_language(language)
    return TEMPLATES[lang][key].format(**kwargs)


def localise_schedule_field(language: str, value: str) -> str:
    if normalise_language(language) == "te-IN":
        return SCHEDULE_FIELD_TE.get(value.strip().lower(), value)
    return value
