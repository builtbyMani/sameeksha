"""Curated top-brand entries for strip OCR (Lane C, 25 Dec 2026).

Why this exists: the bulk lexicon DB/CSV are gitignored and
licence-unverified, so a fresh checkout (or the demo laptop before the
lexicon build) loads only demo-seed + curated-overlay + salt names.
Measured 25 Dec 2026, 14 of the 26 most-used Indian brands the user
named (Crocin, Pan-D, Augmentin 625, Azithral 500, Allegra, Benadryl,
Brufen, Rantac, Thyronorm, Lasix, Asthalin, Sinarest, Montair-LC,
Shelcal-as-printed) were UNASSESSED on exact OCR text simply because
no entry existed. This small hand-curated table closes that gap; it is
NOT a dump of the scraped dataset and must never grow into one.

Rules (same as data/ocr_curated_overlay.json):
  * salts are the standard Indian label composition; dose_mg is null
    when the printed brand does not fix the strength (Thyronorm mcg
    strengths, Brufen 200/400/600, ...) -- never invent a dose.
  * verify_always=true where the formula varies by variant/form
    (Benadryl, Sinarest, Shelcal): exact OCR still confirms one tap.
  * Strength/variant siblings (Augmentin 375, Azithral 250,
    Allegra-M, Montair, Crocin Pain Relief, Rantac-D, Pan 40,
    Glycomet-GP 2, Dolo MF, Telma 40) are real entries so a dropped
    suffix/strength surfaces BOTH candidates as verify instead of
    silently resolving to the wrong variant. Lookalike families in
    matcher._KNOWN_LOOKALIKE_FAMILIES keep their verify guard even
    when the sibling now resolves salts.
  * When the bulk lexicon DB is present these entries merge BEFORE it
    (like the overlay), so cited compositions win dedupe over scrape
    rows for the same folded brand.
"""
from __future__ import annotations


def _s(inn, dose_mg=None):
    return {"inn": inn, "dose_mg": dose_mg}


# Each record: brand, salts, optional aliases / verify_always.
TOP_BRAND_ENTRIES: list[dict] = [
    # --- brands absent from demo seed + overlay ---------------------
    {"brand": "Crocin", "salts": [_s("paracetamol")]},
    {"brand": "Crocin Advance", "salts": [_s("paracetamol", 500)]},
    {"brand": "Crocin Pain Relief",
     "salts": [_s("paracetamol", 650), _s("caffeine", 50)]},
    {"brand": "Pan-D",
     "salts": [_s("pantoprazole", 40), _s("domperidone", 30)]},
    {"brand": "Pan 40", "salts": [_s("pantoprazole", 40)]},
    {"brand": "Augmentin 625",
     "salts": [_s("amoxicillin", 500), _s("clavulanic acid", 125)],
     "aliases": ["Augmentin 625 Duo"]},
    {"brand": "Augmentin 375",
     "salts": [_s("amoxicillin", 250), _s("clavulanic acid", 125)]},
    {"brand": "Azithral 500", "salts": [_s("azithromycin", 500)]},
    {"brand": "Azithral 250", "salts": [_s("azithromycin", 250)]},
    {"brand": "Allegra", "salts": [_s("fexofenadine")]},
    {"brand": "Allegra 120", "salts": [_s("fexofenadine", 120)]},
    {"brand": "Allegra 180", "salts": [_s("fexofenadine", 180)]},
    {"brand": "Allegra-M",
     "salts": [_s("fexofenadine", 120), _s("montelukast", 10)]},
    {"brand": "Benadryl", "verify_always": True,
     "salts": [_s("diphenhydramine"), _s("ammonium chloride"),
               _s("sodium citrate")]},
    {"brand": "Brufen", "salts": [_s("ibuprofen")]},
    {"brand": "Brufen 400", "salts": [_s("ibuprofen", 400)]},
    {"brand": "Rantac", "salts": [_s("ranitidine")]},
    {"brand": "Rantac 150", "salts": [_s("ranitidine", 150)]},
    {"brand": "Rantac-D",
     "salts": [_s("ranitidine", 150), _s("domperidone", 10)]},
    # Levothyroxine strengths are mcg and strip-specific: dose null.
    {"brand": "Thyronorm", "salts": [_s("levothyroxine")]},
    {"brand": "Lasix", "salts": [_s("furosemide", 40)]},
    # Tablet 4 mg and inhaler share the salt; form decides dose.
    {"brand": "Asthalin", "salts": [_s("salbutamol")]},
    {"brand": "Sinarest", "verify_always": True,
     "salts": [_s("paracetamol", 500), _s("phenylephrine", 10),
               _s("chlorpheniramine", 2)]},
    {"brand": "Montair-LC",
     "salts": [_s("montelukast", 10), _s("levocetirizine", 5)]},
    {"brand": "Montair", "salts": [_s("montelukast", 10)]},
    # Bare "Shelcal" as printed: overlay only had Shelcal-500 / XT, so
    # bare OCR wrongly topped at Shelcal XT (extra B-vitamins).
    {"brand": "Shelcal", "verify_always": True,
     "salts": [_s("calcium carbonate", 1250), _s("cholecalciferol")]},
    # --- real siblings for known lookalike families -----------------
    # (previously synthetic known_lookalike placeholders with no salts)
    {"brand": "Dolo MF",
     "salts": [_s("paracetamol", 500), _s("mefenamic acid", 250)]},
    {"brand": "Telma", "salts": [_s("telmisartan")]},
    {"brand": "Telma 40", "salts": [_s("telmisartan", 40)]},
    {"brand": "Glycomet", "salts": [_s("metformin", 500)]},
    {"brand": "Glycomet-GP 2",
     "salts": [_s("glimepiride", 2), _s("metformin", 500)]},
    {"brand": "Ecosprin", "salts": [_s("aspirin")]},
    {"brand": "Atorva 10", "salts": [_s("atorvastatin", 10)]},
    {"brand": "Atorva 40", "salts": [_s("atorvastatin", 40)]},
]
