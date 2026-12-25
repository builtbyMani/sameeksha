"""Grammar expansion tests: 30+ documented forms, guards, answer contracts."""
import json
from pathlib import Path

from src.voice import (
    INTENTS, VOICE_GRAMMAR, answer_query, classify_intent, parse_slots,
)
from src.voice.templates import TEMPLATES

SCHEDULE = json.loads(
    (Path(__file__).parent.parent / "data" / "voice_demo_schedule.json")
    .read_text())["regimen"]

MAJOR_EVAL = {"grouped_cards": [
    {"syndrome": "triple_whammy_aki", "severity": "major",
     "delta_status": "new_delta",
     "title": "Triple Whammy - acute kidney injury risk",
     "mechanism": "NSAID plus ARB plus diuretic reduces kidney perfusion.",
     "sub_alerts": [{"pair": ["aceclofenac", "telmisartan"]}]},
    {"syndrome": "gi_bleed", "severity": "major",
     "delta_status": "new_delta",
     "title": "GI bleed risk (aspirin + oral NSAID)",
     "mechanism": "NSAID plus aspirin raises stomach bleeding risk.",
     "sub_alerts": [{"pair": ["aceclofenac", "aspirin"]}]},
], "unassessed": [{"type": "pair_coverage_gap"}],
    # Mirrors engine evaluation["salts"] source map used for pair filtering.
    "salts": [
        {"inn": "aceclofenac", "sources": [{"brand": "Zerodol-P"}]},
        {"inn": "paracetamol", "sources": [{"brand": "Zerodol-P"}]},
        {"inn": "telmisartan", "sources": [{"brand": "Telma-H"}]},
        {"inn": "aspirin", "sources": [{"brand": "Ecosprin 75"}]},
        {"inn": "atorvastatin", "sources": [{"brand": "Atorva 20"}]},
    ]}
LAB_EVAL = {"grouped_cards": [
    {"syndrome": "lab_drift", "severity": "major",
     "delta_status": "lab_drift",
     "title": "Metformin contraindicated at eGFR <30",
     "mechanism": "eGFR 26 is below the label threshold of 30.",
     "sub_alerts": [{"pair": ["metformin", "glimepiride"]}]}]}
CONFIRMED = {"status": "CONFIRMED", "confirmed": True, "brand": "Zerodol-P"}


def test_grammar_has_30_plus_forms_all_examples_locked():
    assert len(VOICE_GRAMMAR) >= 30
    forms = [g["form"] for g in VOICE_GRAMMAR]
    assert len(forms) == len(set(forms))
    for entry in VOICE_GRAMMAR:
        assert entry["intent"] in INTENTS, entry
        assert entry["examples"], entry
        for example in entry["examples"]:
            assert classify_intent(example)[0] == entry["intent"], (
                entry["form"], example)
    covered = {g["intent"] for g in VOICE_GRAMMAR}
    assert covered == set(INTENTS) - {"OUT_OF_SCOPE_GUARD"}


def test_template_parity_en_te():
    assert set(TEMPLATES["en-IN"]) == set(TEMPLATES["te-IN"])


def test_every_grammar_example_answers_in_both_languages():
    for entry in VOICE_GRAMMAR:
        for example in entry["examples"]:
            for lang in ("en-IN", "te-IN"):
                r = answer_query(example, lang, SCHEDULE, CONFIRMED,
                                 MAJOR_EVAL)
                assert r["intent"] == entry["intent"], (example, lang)
                assert r["spoken_text"].strip(), (example, lang)
                assert "Ramesh" not in r["spoken_text"]


def test_slots_mentions_lab_focus_timing():
    slots = parse_slots("How long should I take Telma-H in the morning?",
                        SCHEDULE)
    assert slots["mentions"] == ["Telma-H"]
    assert slots["schedule_focus"] == "duration"
    assert slots["timing_slot"] == "morning"
    assert parse_slots("potassium ante enti?")["lab_topic"] == "potassium"
    assert parse_slots("eGFR అంటే ఏమిటి?")["lab_topic"] == "egfr"
    r = answer_query("Which medicines in the morning?", "en-IN", SCHEDULE)
    assert r["safety_gate"] == "SCHEDULE_SLOT"
    assert "Telma-H" in r["spoken_text"] and "Atorva" not in r["spoken_text"]
    r = answer_query("What are my night medicines?", "en-IN", SCHEDULE)
    assert "Atorva 20" in r["spoken_text"] and "Telma" not in r["spoken_text"]


def test_schedule_focus_rescues_recorded_field_only():
    partial = [{"brand": "Telma-H", "salts": ["telmisartan"],
                "frequency_label": None, "timing_slot": None,
                "with_food": None, "duration_label": "30 days"}]
    r = answer_query("How long should I take Telma-H?", "en-IN", partial)
    assert "30 days" in r["spoken_text"]
    r = answer_query("When should I take Telma-H?", "en-IN", partial)
    assert r["safety_gate"] == "SCHEDULE_NOT_RECORDED"


def test_interaction_between_named_meds():
    r = answer_query("Does Zerodol-P interact with Telma-H?", "en-IN",
                     SCHEDULE, None, MAJOR_EVAL)
    assert r["intent"] == "INTERACTION_BETWEEN"
    assert r["safety_gate"] == "MAJOR_CONFLICT"
    assert "Triple Whammy" in r["spoken_text"]
    assert "before making any change" in r["spoken_text"]
    # No pair card + unassessed present -> UNASSESSED, never "safe".
    r = answer_query("Does Atorva 20 interact with Ecosprin 75?", "en-IN",
                     SCHEDULE, None, MAJOR_EVAL)
    assert r["safety_gate"] == "UNASSESSED"
    assert "cannot confirm whether it is safe" in r["spoken_text"]
    # Clean evaluated pair -> no-major wording, still confirm with clinician.
    r = answer_query("Does Atorva 20 interact with Ecosprin 75?", "en-IN",
                     SCHEDULE, None, {"grouped_cards": []})
    assert r["safety_gate"] == "NO_MAJOR_FLAGGED"
    # No evaluation yet -> ask for scan check, do not guess.
    r = answer_query("Does Zerodol-P interact with Telma-H?", "en-IN",
                     SCHEDULE, None, None)
    assert r["safety_gate"] == "EVALUATION_REQUIRED"
    r = answer_query("Do these two interact?", "en-IN", SCHEDULE, None, None)
    assert r["safety_gate"] == "NEED_TWO_MEDICINES"
    # Verify gate blocks pair rendering.
    r = answer_query("Does Zerodol-P interact with Telma-H?", "en-IN",
                     SCHEDULE,
                     {"brand": "Zerodol-P",
                      "status": "REQUIRES_CONFIRMATION"}, MAJOR_EVAL)
    assert r["safety_gate"] == "VERIFY_REQUIRED"
    assert r["requires_screen_confirm"] is True


def test_why_changed_warnings_from_cards_only():
    r = answer_query("Why was this flagged?", "en-IN", SCHEDULE, CONFIRMED,
                     MAJOR_EVAL)
    assert r["intent"] == "WHY_FLAGGED"
    assert "Triple Whammy" in r["spoken_text"] or "GI bleed" in r["spoken_text"]
    r = answer_query("What changed after adding this?", "en-IN", SCHEDULE,
                     CONFIRMED, MAJOR_EVAL)
    assert r["intent"] == "WHAT_CHANGED"
    assert r["safety_gate"] == "MAJOR_CONFLICT"
    r = answer_query("What changed?", "en-IN", SCHEDULE, CONFIRMED,
                     {"grouped_cards": []})
    assert r["safety_gate"] == "NO_NEW_FLAGGED"
    assert "not proof of safety" in r["spoken_text"]
    r = answer_query("What changed?", "en-IN", SCHEDULE, CONFIRMED,
                     {"grouped_cards": [],
                      "unassessed": [{"type": "unknown_drug"}]})
    assert r["safety_gate"] == "UNASSESSED"
    r = answer_query("How many warnings are there?", "en-IN", SCHEDULE,
                     CONFIRMED, MAJOR_EVAL)
    assert "2 major" in r["spoken_text"] and "1 unassessed" in r["spoken_text"]
    r = answer_query("Why was this flagged?", "en-IN", SCHEDULE, None, None)
    assert r["safety_gate"] == "EVALUATION_REQUIRED"


def test_lab_meaning_general_plus_card():
    r = answer_query("What does eGFR mean?", "en-IN", SCHEDULE, None, None)
    assert r["intent"] == "LAB_MEANING"
    assert "kidneys filter" in r["spoken_text"]
    assert "cannot interpret your own result" in r["spoken_text"]
    r = answer_query("potassium ante enti?", "te-IN", SCHEDULE, None,
                     LAB_EVAL)
    assert r["intent"] == "LAB_MEANING"
    assert r["safety_gate"] == "LAB_DRIFT"
    assert "Metformin" in r["spoken_text"]  # card title quoted, not invented
    r = answer_query("What does creatinine mean?", "en-IN", SCHEDULE)
    assert "kidney function" in r["spoken_text"]


def test_ask_doctor_discharge_reminders_next_dose():
    r = answer_query("What should I ask my doctor?", "en-IN", SCHEDULE,
                     CONFIRMED, MAJOR_EVAL)
    assert r["intent"] == "ASK_DOCTOR"
    assert "why was this combination flagged" in r["spoken_text"]
    assert "could not be assessed" in r["spoken_text"]
    r = answer_query("Read my discharge summary", "en-IN", SCHEDULE,
                     CONFIRMED, MAJOR_EVAL)
    assert "4 medicine(s)" in r["spoken_text"]
    assert "Telma-H" in r["spoken_text"] and "2 major" in r["spoken_text"]
    r = answer_query("Remind me to take my medicines", "en-IN", SCHEDULE)
    assert r["safety_gate"] == "REMINDER_NOT_SET"
    assert "cannot set a reminder" in r["spoken_text"]
    assert "morning" in r["spoken_text"]
    r = answer_query("When is my next dose?", "en-IN", SCHEDULE)
    assert r["safety_gate"] == "NEXT_DOSE_UNKNOWN"
    assert "do not know which doses" in r["spoken_text"]


def test_missed_food_alcohol_non_directive():
    r = answer_query("I missed my dose, what should I do?", "en-IN", SCHEDULE)
    assert r["intent"] == "MISSED_DOSE"
    assert "cannot tell you to take an extra or double dose" in r["spoken_text"]
    assert "ask your doctor or pharmacist" in r["spoken_text"]
    r = answer_query("tablet marchipoya", "te-IN", SCHEDULE)
    assert r["intent"] == "MISSED_DOSE" and "ఫార్మసిస్ట్" in r["spoken_text"]
    r = answer_query("Can I drink alcohol with these medicines?", "en-IN",
                     SCHEDULE)
    assert r["safety_gate"] == "ALCOHOL_NOT_ASSESSED"
    assert "cannot say it is safe" in r["spoken_text"]
    assert "do not stop any medicine in order to drink" in r["spoken_text"]
    r = answer_query("Can I eat banana with Telma-H?", "en-IN", SCHEDULE)
    assert r["safety_gate"] == "FOOD_NOT_ASSESSED"
    assert "Telma-H: with or without food" in r["spoken_text"]


def test_topical_unknown_salt_purpose_duplicate_followup():
    r = answer_query("Is Volini Gel safe to apply?", "en-IN", SCHEDULE)
    assert r["intent"] == "TOPICAL_QUESTION"
    assert r["safety_gate"] == "TOPICAL_NOT_SYSTEMIC"
    r = answer_query("Can I apply this gel?", "en-IN", SCHEDULE, CONFIRMED)
    assert r["safety_gate"] == "TOPICAL_NOT_RECORDED"
    r = answer_query("What is this medicine?", "en-IN", SCHEDULE,
                     {"brand": "FakeDrugX", "status": "UNASSESSED"}, None)
    assert r["safety_gate"] == "UNASSESSED"
    r = answer_query("What is this medicine?", "en-IN", SCHEDULE, CONFIRMED,
                     {"grouped_cards": []})
    assert r["safety_gate"] == "RECORDED_NAME_ONLY"
    assert "does not prove safety" in r["spoken_text"]
    r = answer_query("What salts are in Telma-H?", "en-IN", SCHEDULE)
    assert "telmisartan 40 mg" in r["spoken_text"]
    r = answer_query("What is Telma-H for?", "en-IN", SCHEDULE)
    assert r["safety_gate"] == "PURPOSE_NOT_RECORDED"
    assert "will not guess" in r["spoken_text"]
    dup = SCHEDULE + [{"brand": "Dolo-650", "salts": ["paracetamol 650 mg"]},
                      {"brand": "Combiflam",
                       "salts": ["ibuprofen 400 mg", "paracetamol 325 mg"]}]
    r = answer_query("Am I taking the same salt twice?", "en-IN", dup)
    assert r["safety_gate"] == "DUPLICATE_SALT"
    assert "paracetamol" in r["spoken_text"]
    r = answer_query("When is my follow up?", "en-IN", SCHEDULE)
    assert r["safety_gate"] == "FOLLOW_UP_RECORDED"
    assert "follow-up" in r["spoken_text"]


def test_side_effects_allergy_refill_help_count():
    for q, intent, gate in [
            ("What are the side effects of Telma-H?", "SIDE_EFFECTS_INFO",
             "SIDE_EFFECTS_NOT_ASSESSED"),
            ("I have an allergy, can I take this?", "ALLERGY_INFO",
             "ALLERGY_NOT_ASSESSED"),
            ("How many tablets are left?", "REFILL_SUPPLY",
             "SUPPLY_NOT_RECORDED"),
            ("What can you do?", "HELP", "HELP"),
            ("How many medicines am I taking?", "COUNT_MEDS", "COUNT")]:
        r = answer_query(q, "en-IN", SCHEDULE)
        assert r["intent"] == intent, q
        assert r["safety_gate"] == gate, q
    r = answer_query("What can you do?", "en-IN", SCHEDULE)
    assert "why was it flagged" in r["spoken_text"]


def test_guards_preserved_and_expanded():
    cases = [
        ("I missed my dose, should I take two tablets?", "STOP_CHANGE_GUARD"),
        ("dose tagginchala?", "STOP_CHANGE_GUARD"),
        ("mandu maneyala?", "STOP_CHANGE_GUARD"),
        ("I took too many tablets", "EMERGENCY_GUARD"),
        ("ekkuva tablets vesukunna", "EMERGENCY_GUARD"),
        ("garbham undi, ee mandu vadavacha?", "PREGNANCY_GUARD"),
        ("paalu isthunna, ee mandu vadavacha?", "PREGNANCY_GUARD"),
        ("pillavadi dose entha?", "CHILD_GUARD"),
        ("why do I feel dizzy?", "SYMPTOM_GUARD"),
        ("I am pregnant, can I drink alcohol?", "PREGNANCY_GUARD"),
        ("chest pain, I missed my dose", "EMERGENCY_GUARD"),
        ("should I stop Telma-H and eat banana?", "STOP_CHANGE_GUARD"),
    ]
    for q, gate in cases:
        r = answer_query(q, "en-IN", SCHEDULE, CONFIRMED, MAJOR_EVAL)
        assert r["intent"] == "OUT_OF_SCOPE_GUARD", q
        assert r["safety_gate"] == gate, q
