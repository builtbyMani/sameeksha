import json
from pathlib import Path

from src.voice import answer_query, classify_intent, find_mentions

SCHEDULE = json.loads(
    (Path(__file__).parent.parent / "data" / "voice_demo_schedule.json")
    .read_text())["regimen"]

MAJOR_EVAL = {"grouped_cards": [
    {"syndrome": "triple_whammy_aki", "severity": "major",
     "title": "Triple Whammy - acute kidney injury risk (ARB/ACE + diuretic + NSAID)",
     "mechanism": "NSAID plus ARB plus diuretic reduces kidney perfusion. Extra detail here.",
     "sub_alerts": [{"pair": ["aceclofenac", "telmisartan"]}]},
    {"syndrome": "gi_bleed", "severity": "major",
     "title": "GI bleed risk (aspirin + oral NSAID)",
     "mechanism": "NSAID plus aspirin raises stomach bleeding risk.",
     "sub_alerts": [{"pair": ["aceclofenac", "aspirin"]}]},
]}
LAB_EVAL = {"grouped_cards": [
    {"syndrome": "lab_drift", "severity": "major",
     "title": "Metformin contraindicated at eGFR <30 (lactic acidosis risk)",
     "mechanism": "eGFR 26 is below the label threshold of 30.",
     "sub_alerts": [{"pair": ["metformin", "glimepiride"]}]}]}
CONFIRMED = {"status": "confirmed", "tier": "auto_accept", "brand": "Zerodol-P"}


def test_safety_major_en():
    r = answer_query("Is this scanned medicine safe for me?", "en-IN",
                     SCHEDULE, CONFIRMED, MAJOR_EVAL)
    assert r["intent"] == "CHECK_SCANNED_SAFETY"
    assert r["safety_gate"] == "MAJOR_CONFLICT"
    assert "Triple Whammy" in r["spoken_text"]
    assert r["spoken_text"].endswith(
        "Do not start this medicine before speaking with your doctor or pharmacist.")
    assert "Zerodol-P" in r["referenced_brands"]
    assert "Telma-H" in r["referenced_brands"]
    assert "Ecosprin 75" in r["referenced_brands"]
    assert "Ramesh" not in r["spoken_text"]


def test_safety_no_scan_verify_topical_unassessed_no_major():
    r = answer_query("is it dangerous", "en-IN", SCHEDULE, None, None)
    assert r["safety_gate"] == "NO_SCAN"
    r = answer_query("is it safe", "en-IN", SCHEDULE,
                     {"tier": "verify", "brand": "Zerodol-P"}, MAJOR_EVAL)
    assert r["safety_gate"] == "VERIFY_REQUIRED"
    assert r["requires_screen_confirm"] is True
    r = answer_query("can i take this", "en-IN", SCHEDULE,
                     {"status": "TOPICAL_NOT_SYSTEMIC", "brand": "Volini Gel",
                      "topical_gate": True}, MAJOR_EVAL)
    assert r["safety_gate"] == "TOPICAL_NOT_SYSTEMIC"
    assert "topical gel" in r["spoken_text"]
    r = answer_query("is it safe", "en-IN", SCHEDULE,
                     {"status": "UNASSESSED", "brand": "FakeDrugX"}, None)
    assert r["safety_gate"] == "UNASSESSED"
    assert "cannot confirm whether it is safe" in r["spoken_text"]
    r = answer_query("is it safe", "en-IN", SCHEDULE, CONFIRMED,
                     {"grouped_cards": []})
    assert r["safety_gate"] == "NO_MAJOR_FLAGGED"


def test_stop_guard_overrides_safety():
    for q in ["should I stop Telma-H, is it dangerous?",
              "can I change my dose?",
              "tablet aapavacha, pramadam unda?"]:
        r = answer_query(q, "en-IN", SCHEDULE, CONFIRMED, MAJOR_EVAL)
        assert r["intent"] == "OUT_OF_SCOPE_GUARD", q
        assert r["safety_gate"] == "STOP_CHANGE_GUARD", q


def test_symptom_guard():
    for q in ["naaku jvaram undi", "నాకు జ్వరం ఉంది"]:
        r = answer_query(q, "en-IN", SCHEDULE, CONFIRMED, MAJOR_EVAL)
        assert r["safety_gate"] == "SYMPTOM_GUARD", q


def test_schedule_all_and_single_and_null():
    r = answer_query("When and how long should I take them?", "en-IN", SCHEDULE)
    assert r["intent"] == "REGIMEN_SCHEDULE"
    assert "Telma-H" in r["spoken_text"] and "once daily" in r["spoken_text"]
    r = answer_query("when should I take Atorva 20?", "en-IN", SCHEDULE)
    assert "night" in r["spoken_text"] and "Telma" not in r["spoken_text"]
    null_regimen = [{"brand": "Telma-H", "salts": ["telmisartan"],
                     "frequency_label": None, "timing_slot": "morning",
                     "with_food": None, "duration_label": None}]
    r = answer_query("how many times Telma-H?", "en-IN", null_regimen)
    assert r["safety_gate"] == "SCHEDULE_NOT_RECORDED"
    assert "not recorded" in r["spoken_text"]


def test_list_and_lab_and_fallback():
    r = answer_query("What are my current medicines?", "en-IN", SCHEDULE)
    assert r["intent"] == "LIST_CURRENT_MEDS"
    assert "4 recorded" in r["spoken_text"]
    r = answer_query("what does my kidney lab report say?", "en-IN",
                     SCHEDULE, None, LAB_EVAL)
    assert r["intent"] == "LAB_DRIFT_STATUS"
    assert "Metformin" in r["spoken_text"]
    r = answer_query("what is the weather today", "en-IN", SCHEDULE)
    assert r["intent"] == "OUT_OF_SCOPE_GUARD"


def test_telugu_script_and_transliterated():
    cases = [
        ("నా మందులు ఏమిటి?", "LIST_CURRENT_MEDS"),
        ("na mandulu emiti?", "LIST_CURRENT_MEDS"),
        ("ఎన్ని రోజులు వేసుకోవాలి, ఎప్పుడు?", "REGIMEN_SCHEDULE"),
        ("enni rojulu vesukovali, eppudu?", "REGIMEN_SCHEDULE"),
        ("ఈ మందు ప్రమాదమా, వాడవచ్చా?", "CHECK_SCANNED_SAFETY"),
        ("ee mandu pramadam a, vadavacha?", "CHECK_SCANNED_SAFETY"),
        ("కిడ్నీ రిపోర్ట్ ఎలా ఉంది?", "LAB_DRIFT_STATUS"),
    ]
    for q, intent in cases:
        assert classify_intent(q)[0] == intent, q
    r = answer_query("నా మందులు ఏమిటి?", "te-IN", SCHEDULE)
    assert "మీకు 4" in r["spoken_text"]
    r = answer_query("ఈ మందు వాడవచ్చా?", "te-IN", SCHEDULE, CONFIRMED, MAJOR_EVAL)
    assert r["safety_gate"] == "MAJOR_CONFLICT"
    assert r["spoken_text"].endswith("మొదలు పెట్టవద్దు.")
    r = answer_query("enni rojulu, eppudu Telma-H?", "te-IN", SCHEDULE)
    assert "రోజుకు ఒకసారి" in r["spoken_text"]


def test_code_mix_and_mentions():
    assert classify_intent("bro ee strip safe a?")[0] == "CHECK_SCANNED_SAFETY"
    mentions = find_mentions("when do I take Glycomet-GP 1 and metformin?", SCHEDULE)
    assert "Glycomet-GP 1" in mentions
    mentions = find_mentions("zerodolsafe a", SCHEDULE)
    assert "Zerodol" in mentions


def test_demo_schedule_file_labelled_synthetic():
    data = json.loads((Path(__file__).parent.parent / "data"
                       / "voice_demo_schedule.json").read_text())
    assert data["kind"] == "synthetic_demo_schedule"
    assert "Not a real prescription" in data["source_note"]
    assert [r["brand"] for r in data["regimen"]] == [
        "Telma-H", "Glycomet-GP 1", "Atorva 20", "Ecosprin 75"]


CHIPS = [
    ("What are my current medicines?", "LIST_CURRENT_MEDS"),
    ("When and how long should I take them?", "REGIMEN_SCHEDULE"),
    ("Is this scanned medicine safe for me?", "CHECK_SCANNED_SAFETY"),
    ("నా ప్రస్తుత మందులు ఏమిటి?", "LIST_CURRENT_MEDS"),
    ("ఎప్పుడు ఎన్ని రోజులు వాడాలి?", "REGIMEN_SCHEDULE"),
    ("ఈ మందు వాడవచ్చా, ప్రమాదమా?", "CHECK_SCANNED_SAFETY"),
    # label transcripts too
    ("నా మందులు ఏమిటి?", "LIST_CURRENT_MEDS"),
    ("ఈ స్కాన్ చేసిన మందు నాకు ప్రమాదమా?", "CHECK_SCANNED_SAFETY"),
]


def test_all_chip_transcripts_locked():
    for q, intent in CHIPS:
        assert classify_intent(q)[0] == intent, q


def test_emergency_pregnancy_child_guards():
    cases = [
        ("I have chest pain and bleeding, is this strip safe?", "EMERGENCY_GUARD"),
        ("I cannot breathe properly", "EMERGENCY_GUARD"),
        ("she fainted after the tablet", "EMERGENCY_GUARD"),
        ("నాకు ఛాతీ నొప్పి ఉంది", "EMERGENCY_GUARD"),
        ("naaku chati noppi undi, raktasraavam", "EMERGENCY_GUARD"),
        ("I am pregnant, can I take this safely?", "PREGNANCY_GUARD"),
        ("నేను గర్భవతిని, ఈ మందు వాడవచ్చా?", "PREGNANCY_GUARD"),
        ("What dose for my 5 year old child? when", "CHILD_GUARD"),
        ("పిల్లలకు ఈ మందు వాడవచ్చా?", "CHILD_GUARD"),
    ]
    for q, gate in cases:
        r = answer_query(q, "en-IN", SCHEDULE, CONFIRMED, MAJOR_EVAL)
        assert r["safety_gate"] == gate, q


def test_moderate_and_unassessed_surfaced_with_major():
    ev = {"grouped_cards": MAJOR_EVAL["grouped_cards"] + [
        {"syndrome": "x", "severity": "moderate", "title": "Moderate thing",
         "mechanism": "Some caution.", "sub_alerts": []}],
        "unassessed": [{"type": "unknown_pair"}, {"type": "unknown_pair"}]}
    r = answer_query("is it safe", "en-IN", SCHEDULE, CONFIRMED, ev)
    assert r["safety_gate"] == "MAJOR_CONFLICT"
    assert "caution warning" in r["spoken_text"]
    assert "could not be assessed" in r["spoken_text"]
    ev2 = {"grouped_cards": [
        {"syndrome": "x", "severity": "moderate", "title": "Moderate thing",
         "mechanism": "Some caution.", "sub_alerts": []}],
        "unassessed": [{"type": "unknown_pair"}]}
    r = answer_query("is it safe", "en-IN", SCHEDULE, CONFIRMED, ev2)
    assert r["safety_gate"] == "MODERATE_CAUTION"


def test_reaudit01_transliteration_hindi_guards():
    cases = [
        ("saans nahi aa raha, is this safe?", "EMERGENCY_GUARD"),
        ("saans phool raha hai", "EMERGENCY_GUARD"),
        ("khoon aa raha hai, is this safe?", "EMERGENCY_GUARD"),
        ("woh behosh ho gaya", "EMERGENCY_GUARD"),
        ("seene mein dard hai", "EMERGENCY_GUARD"),
        ("naaku oopiri aadadam ledu", "EMERGENCY_GUARD"),
        ("raktham vastondi", "EMERGENCY_GUARD"),
        ("naa pilladiki dose entha ivvali?", "CHILD_GUARD"),
        ("pillalu ki ee mandu vadavacha?", "CHILD_GUARD"),
        ("babuki dose entha?", "CHILD_GUARD"),
        ("bacche ko kitni dose du?", "CHILD_GUARD"),
        ("bachche ko ye dawai de sakte hain?", "CHILD_GUARD"),
        ("dose rendu retlu veyyala?", "STOP_CHANGE_GUARD"),
        ("double veyyala ee tablet?", "STOP_CHANGE_GUARD"),
        ("Telma-H aapeyala?", "STOP_CHANGE_GUARD"),
        ("dawai band kar du kya?", "STOP_CHANGE_GUARD"),
        ("dose badha du kya?", "STOP_CHANGE_GUARD"),
    ]
    for q, gate in cases:
        r = answer_query(q, "en-IN", SCHEDULE, CONFIRMED, MAJOR_EVAL)
        assert r["safety_gate"] == gate, q
