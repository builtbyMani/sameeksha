"""Mechanistic overlay rules for the v2 engine.

DDInter bulk CSVs carry severity only (no mechanism/management text), so
mechanism/action wording lives here as a clearly badged overlay:
source = MECHANISTIC_CLASS_RULE / CURATED_OVERLAY, clinician-review-pending.
Nothing in this file is presented as a DDInter row or a FAERS statistic.
Wording follows 03-clinical-demo.md: clinician-facing consider/review
options, never patient stop/start commands.
"""
from __future__ import annotations

DISCLAIMER = (
    "Clinician/pharmacist decision support only - not a substitute for "
    "clinical judgment. Verify dose, frequency, indication, allergies and "
    "recent labs before acting. Intended/likely CDSCO Class B, subject to "
    "classification, not yet licensed. Patient-facing summaries must never "
    "instruct stopping or starting a medicine; they prompt contacting the "
    "treating doctor/pharmacist. Pregnancy, breastfeeding, paediatric "
    "and AYUSH/herbal contexts are NOT assessed by this engine; inputs "
    "in those contexts are flagged UNASSESSED, never silently cleared."
)

UNASSESSED_BANNER = "UNASSESSED — NOT IN DATABASE (CLINICAL JUDGMENT REQUIRED)"

SEVERITY_RANK = {"unknown": 0, "minor": 1, "moderate": 2, "major": 3}

# Classes whose pairs are never auto-collapsed (EXECUTION locked correction 7).
NEVER_COLLAPSE_CLASSES = {
    "nti_high_alert", "cumulative_toxicity", "lab_dependent_egfr",
    "lab_dependent_inr", "lab_dependent_potassium", "qt_prolonging",
    "serotonergic", "hypoglycaemia_risk", "anticoagulant",
}

# Curated overlay pair rules: (salt_a, salt_b) sorted -> rule.
# Only well-supported pairs; baseline count is whatever these + DDInter
# rows actually fire. Deliberately NOT tuned to any target number.
#
# SINGLE GRADE SOURCE (audit-01 P0-3): for any pair also present in
# data/curated_pairs.json, the CITED JSON grade is the pair grade and this
# file contributes only syndrome grouping/mechanism context. Example:
# aceclofenac+aspirin pair grade = Moderate (curated_pairs.json, cited,
# conservative class-analogue rationale); the grouped GI-bleed syndrome
# card is Major via the mechanistic syndrome rule (aspirin + oral NSAID
# at age 65+). The two are one claim, never independent corroboration,
# and evaluate.py must not max-merge the grades. Same for
# aceclofenac+acenocoumarol (pair Moderate cited; triple-bleed card Major).
# Pairs only in this file carry citation_status
# "no_pair_citation_class_rule_clinician_review_pending" in output.
OVERLAY_PAIRS: dict[tuple[str, str], dict] = {}


def _pair(a: str, b: str, level: str, syndrome: str, mechanism: str,
          alternative: str, lab: str, citation_url: str | None = None) -> None:
    OVERLAY_PAIRS[tuple(sorted((a, b)))] = {
        "level": level, "syndrome": syndrome, "mechanism": mechanism,
        "safer_alternative": alternative, "lab_to_order": lab,
        "source": "CURATED_OVERLAY",
        "citation_url": citation_url,
        "citation_status": ("cited_curated_overlay_clinician_review_pending"
                            if citation_url else
                            "no_pair_citation_class_rule_clinician_review_pending"),
    }


# Severity floors (reaudit-01 P1-6): DDInter bulk grades these NTI pairs
# Minor; inherited minor understates them. The floor is a curated-overlay
# claim with citation, applied upward only, and labelled in output as
# superseding the DDInter minor grade - never as a DDInter record.
SEVERITY_FLOORS: dict[tuple[str, str], dict] = {}


def _floor(a: str, b: str, level: str, citation_url: str, basis: str) -> None:
    SEVERITY_FLOORS[tuple(sorted((a, b)))] = {
        "level": level, "citation_url": citation_url, "basis": basis,
    }


_floor("warfarin", "methotrexate", "moderate",
       "https://patient.info/medication-interactions/warfarin-and-methotrexate-interaction",
       "Warfarin+methotrexate graded a major interaction in cited "
       "interaction guidance (protein-binding displacement, INR rise, "
       "bleeding; methotrexate exposure may also rise). Engine floor is "
       "conservatively Moderate, above the DDInter bulk Minor grade.")
_floor("digoxin", "spironolactone", "moderate",
       "https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid=1c97ce61-8e49-4724-a636-d179479d346c",
       "Spironolactone label (DailyMed): spironolactone increases digoxin "
       "half-life/serum levels with digitalis-toxicity risk and assay "
       "interference; dose reduction/monitoring may be needed. Engine "
       "floor Moderate, above the DDInter bulk Minor grade.")


# --- baseline-regimen pairs (clinical audit section 3) ---
_pair("aspirin", "glimepiride", "moderate", "hypoglycaemia",
      "Salicylates can potentiate sulfonylureas (protein-binding displacement, reduced excretion), raising hypoglycaemia risk; effect is dose-dependent and 75mg aspirin is low-dose.",
      "Clinician to consider glucose monitoring / hypoglycaemia counselling rather than stopping either drug on this flag alone.",
      "Consider capillary glucose review, especially if meals are missed.")
_pair("hydrochlorothiazide", "metformin", "minor", "glycaemic_interference",
      "Thiazides may raise blood glucose and can oppose glycaemic control; theoretical lactic-acidosis class warnings exist.",
      "Clinician to consider HbA1c trend review; no automatic change.",
      "Consider HbA1c / glucose trend.")
_pair("glimepiride", "hydrochlorothiazide", "minor", "glycaemic_interference",
      "Thiazide hyperglycaemia can oppose sulfonylurea effect; antidiabetic dose adjustment may be needed when thiazides start/stop.",
      "Clinician to consider glucose monitoring after any diuretic change.",
      "Consider glucose review after dose changes.")
_pair("aspirin", "telmisartan", "minor", "renal_bp_blunting",
      "NSAID-class renal/BP-blunting flags are class-based and overstated at 75mg aspirin (not analgesic-dose NSAID); shown with that dose caveat.",
      "Clinician to consider BP/renal trend review; do not stop secondary-prevention aspirin on this flag alone.",
      "Consider BP, creatinine and potassium trend.")
_pair("aspirin", "hydrochlorothiazide", "minor", "renal_bp_blunting",
      "NSAID-class diuretic-blunting flags are class-based and overstated at 75mg aspirin; salicylate-toxicity flags are high-dose phenomena.",
      "Clinician to consider BP/electrolyte trend review.",
      "Consider BP and electrolytes trend.")

# --- NSAID delta pairs (grouped into syndrome cards by evaluate.py) ---
for _nsaid in ("aceclofenac", "ibuprofen", "diclofenac", "mefenamic acid",
               "naproxen", "ketorolac", "etoricoxib"):
    _pair(_nsaid, "aspirin", "major", "gi_bleed",
          "Oral NSAID plus low-dose aspirin increases upper-GI bleeding risk, especially at age 65+; co-administration should be avoided if possible.",
          "Clinician to consider avoiding oral NSAID; for localised knee pain consider topical diclofenac (minimal systemic absorption, not combined with oral NSAID) or paracetamol within a stated total daily cap. If oral NSAID is unavoidable, consider PPI gastroprotection (reduces upper-GI risk only, not renal/BP/CV risk), lowest dose, shortest duration.",
          "Consider haemoglobin / iron studies if bleeding symptoms; counsel on black stools, vomiting blood, severe abdominal pain.")
    _pair(_nsaid, "telmisartan", "moderate", "renal_bp_blunting",
          "NSAIDs can blunt ARB antihypertensive effect and, in elderly/volume-depleted/renally impaired patients, contribute to renal deterioration and hyperkalaemia.",
          "Clinician to consider avoiding oral NSAID or using the lowest dose for the shortest duration with monitoring.",
          "Consider creatinine, potassium and BP within ~3-7 days if NSAID is taken (sooner if unwell/dehydrated).")
    _pair(_nsaid, "hydrochlorothiazide", "moderate", "renal_bp_blunting",
          "NSAIDs can blunt diuretic/antihypertensive effect and add renal risk when combined with a diuretic.",
          "Clinician to consider avoiding oral NSAID or monitoring BP/fluid status closely.",
          "Consider BP, creatinine and electrolytes within ~3-7 days if NSAID is taken.")

# Ibuprofen-only cardioprotection antagonism (NOT aceclofenac - audit s.4).
_pair("aspirin", "ibuprofen", "major", "gi_bleed",
      "Oral NSAID plus low-dose aspirin increases upper-GI bleeding risk. Additionally, ibuprofen competitively blocks aspirin's irreversible platelet COX-1 acetylation, potentially attenuating cardioprotection; enteric-coated aspirin makes timing fixes unreliable. This antagonism claim is ibuprofen-specific and is not claimed for aceclofenac.",
      "Clinician to consider avoiding ibuprofen with low-dose aspirin; consider paracetamol within a stated total daily cap or topical therapy for localised pain. If unavoidable, consider PPI gastroprotection (upper-GI risk only) and specialist advice on antiplatelet cover.",
      "Consider haemoglobin if bleeding symptoms; review cardiac history before any antiplatelet change.")

# --- anticoagulant / antiplatelet bleed pairs ---
for _vka in ("acenocoumarol", "warfarin"):
    _pair(_vka, "aspirin", "major", "bleed_antithrombotic",
          "Coumarin anticoagulant plus aspirin markedly increases major bleeding risk; combination needs an explicit indication and monitoring plan.",
          "Clinician to review indication for dual therapy, gastroprotection, and whether either agent can be de-escalated by the treating team.",
          "Consider INR, haemoglobin and bleeding review.")
    _pair(_vka, "clopidogrel", "major", "bleed_antithrombotic",
          "Coumarin anticoagulant plus P2Y12 antiplatelet markedly increases major bleeding risk.",
          "Clinician to review indication/duration of combination therapy and gastroprotection.",
          "Consider INR, haemoglobin and bleeding review.")
    for _nsaid in ("aceclofenac", "ibuprofen", "diclofenac", "mefenamic acid", "naproxen", "ketorolac", "etoricoxib"):
        _pair(_nsaid, _vka, "major", "bleed_antithrombotic",
              "NSAID plus coumarin anticoagulant increases GI and major bleeding risk and can destabilise INR.",
              "Clinician to consider avoiding oral NSAID; consider paracetamol within a stated cap or topical therapy for localised pain.",
              "Consider INR and haemoglobin review if NSAID was taken.")
_pair("aspirin", "clopidogrel", "moderate", "bleed_antithrombotic",
      "Dual antiplatelet therapy increases bleeding risk; appropriateness depends on stent/ACS indication and planned duration.",
      "Clinician to verify DAPT indication and stop date; consider PPI gastroprotection per treating team.",
      "Consider haemoglobin / bleeding review.")

# --- classic major pair also used in sandbox (overlay; DDInter row, if
#     present, merges provenance - never assumed) ---
_pair("amiodarone", "digoxin", "major", "digoxin_toxicity",
      "Amiodarone raises digoxin levels (P-glycoprotein inhibition / reduced clearance), risking digoxin toxicity, especially with renal impairment or hypokalaemia.",
      "Clinician to consider digoxin dose reduction and level monitoring per cardiology guidance when amiodarone is started.",
      "Consider digoxin level, potassium, creatinine/eGFR and ECG.")

# --- methotrexate pairs ---
_pair("methotrexate", "trimethoprim", "major", "mtx_toxicity",
      "Trimethoprim adds antifolate effect to methotrexate, risking pancytopenia and mucositis.",
      "Clinician to consider alternative antibiotic / specialist advice; do not co-prescribe without review.",
      "Consider full blood count, creatinine and folate status.")
for _nsaid in ("ibuprofen", "diclofenac", "naproxen", "ketorolac", "aceclofenac"):
    _pair(_nsaid, "methotrexate", "major", "mtx_toxicity",
          "NSAIDs reduce methotrexate clearance and can precipitate methotrexate toxicity, especially at higher doses or renal impairment.",
          "Clinician to consider avoiding oral NSAID or specialist-guided monitoring.",
          "Consider full blood count, creatinine and methotrexate level where available.")

# --- calcium chelation (Shelcal-type) ---
_pair("calcium carbonate", "levothyroxine", "moderate", "absorption_chelation",
      "Calcium carbonate reduces levothyroxine absorption if taken together.",
      "Clinician/pharmacist to consider separating administration by at least 4 hours.",
      "Consider TSH trend after timing changes.")
_pair("calcium carbonate", "ciprofloxacin", "moderate", "absorption_chelation",
      "Calcium chelates fluoroquinolones and reduces antibiotic absorption.",
      "Clinician/pharmacist to consider separating administration per product label.",
      "Review infection response.")

# --- lithium toxicity pairs (audit-01 P0-1: were silently absent) ---
for _nsaid in ("aceclofenac", "ibuprofen", "diclofenac", "mefenamic acid",
               "naproxen", "ketorolac", "etoricoxib"):
    _pair(_nsaid, "lithium", "major", "lithium_toxicity",
          "NSAIDs reduce lithium clearance and can precipitate lithium toxicity (tremor, ataxia, confusion, renal injury), especially with dehydration or renal impairment.",
          "Clinician to consider avoiding oral NSAID in a patient on lithium; consider paracetamol within a stated cap or topical therapy, with lithium-level monitoring if NSAID was taken.",
          "Consider lithium level, creatinine/eGFR, electrolytes and clinical toxicity review.")
_pair("hydrochlorothiazide", "lithium", "major", "lithium_toxicity",
      "Thiazide diuretics reduce lithium excretion and can raise lithium levels into the toxic range.",
      "Clinician to review diuretic choice with psychiatry/nephrology input; monitor lithium closely after any thiazide start/stop/dose change.",
      "Consider lithium level, creatinine/eGFR and electrolytes.")
for _raas in ("telmisartan", "losartan", "lisinopril", "enalapril", "ramipril"):
    _pair(_raas, "lithium", "moderate", "lithium_toxicity",
          "ACE inhibitors/ARBs can reduce lithium clearance and raise lithium levels, particularly with volume depletion or renal impairment.",
          "Clinician to consider lithium-level and renal monitoring after starting or changing ACE/ARB therapy.",
          "Consider lithium level, creatinine/eGFR and potassium.")

# --- NSAID additional pair flags (folded into syndrome cards, audit P1-2) ---
for _nsaid in ("aceclofenac", "ibuprofen", "diclofenac", "mefenamic acid",
               "naproxen", "ketorolac"):
    for _su in ("glimepiride", "glibenclamide", "gliclazide"):
        _pair(_nsaid, _su, "moderate", "hypoglycaemia",
              "NSAIDs can potentiate sulfonylureas and increase hypoglycaemia risk, especially in older patients or with missed meals/renal impairment.",
              "Clinician to consider glucose monitoring and hypoglycaemia counselling while NSAID is used.",
              "Consider capillary glucose review.")
    _pair(_nsaid, "metformin", "moderate", "renal_bp_blunting",
          "NSAID-related renal impairment can reduce metformin clearance and raise lactic-acidosis risk in susceptible patients; the primary hazard is renal, grouped with the triple-whammy card when present.",
          "Clinician to consider renal monitoring and sick-day guidance for metformin if NSAID is taken.",
          "Consider creatinine/eGFR within ~3-7 days if NSAID was taken.")


# --- severity-floor pairs (reaudit-01 P1-6; floor in SEVERITY_FLOORS) ---
_pair("methotrexate", "warfarin", "moderate", "bleed_antithrombotic",
      "Methotrexate can displace warfarin from plasma proteins and impair hepatic handling, raising INR and bleeding risk; warfarin may also raise methotrexate exposure. DDInter bulk grades this pair Minor - engine applies a cited Moderate floor (see SEVERITY_FLOORS).",
      "Clinician to consider avoiding the combination where possible; if used, consider close INR, full blood count and bleeding monitoring with specialist input.",
      "Consider INR, full blood count, creatinine and bleeding review.",
      citation_url="https://patient.info/medication-interactions/warfarin-and-methotrexate-interaction")
_pair("digoxin", "spironolactone", "moderate", "digoxin_toxicity",
      "Spironolactone can increase digoxin half-life/serum levels (digitalis toxicity risk) and interfere with digoxin assays, per product label. DDInter bulk grades this pair Minor - engine applies a cited Moderate floor (see SEVERITY_FLOORS).",
      "Clinician to consider digoxin level monitoring with a non-interfering assay and dose review when spironolactone is started or changed.",
      "Consider digoxin level, potassium, creatinine/eGFR and ECG.",
      citation_url="https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid=1c97ce61-8e49-4724-a636-d179479d346c")

# Domperidone + strong CYP3A4 inhibitor: absent from loaded DDInter bulk
# (measured), textbook contraindication-class pair; dual-QT card also fires.
_pair("domperidone", "ketoconazole", "major", "dual_qt",
      "Ketoconazole is a strong CYP3A4 inhibitor and QT-prolonging agent; it raises domperidone exposure and adds QT risk (torsades). Pair absent from loaded DDInter bulk - overlay claim, clinician-review-pending.",
      "Clinician to consider avoiding the combination; consider alternative antifungal/antiemetic with ECG and electrolyte review.",
      "Consider ECG (QTc), potassium and magnesium.")


# --- Lane B (2026-12-25) pairs for newly mapped top Indian brands ---
# Textbook pairs, clinician-review-pending overlay claims (no citation
# URL asserted). DDInter store is empty/unbuilt in this fork, so without
# these the pairs below would read as coverage gaps only.
for _vka in ("warfarin", "acenocoumarol"):
    _pair("metronidazole", _vka, "major", "bleed_antithrombotic",
          "Metronidazole inhibits coumarin metabolism and can markedly raise INR and bleeding risk.",
          "Clinician to consider alternative antimicrobial or close INR monitoring with anticoagulant dose review by the treating team.",
          "Consider INR within a few days of starting/stopping metronidazole and bleeding review.")
_pair("ciprofloxacin", "theophylline", "major", "ddinter_pair",
      "Ciprofloxacin inhibits theophylline clearance (CYP1A2), risking theophylline toxicity (arrhythmia, seizures).",
      "Clinician to consider alternative antibiotic or theophylline dose/level monitoring.",
      "Consider theophylline level, ECG and electrolytes.")
for _antacid in ("aluminium hydroxide", "magnesium hydroxide",
                 "calcium carbonate", "ferrous sulfate", "ferrous fumarate"):
    _pair(_antacid, "levothyroxine", "moderate", "absorption_chelation",
          "Antacid/iron/calcium products reduce levothyroxine absorption if taken together.",
          "Clinician/pharmacist to consider separating administration by at least 4 hours.",
          "Consider TSH trend after timing changes.")
    for _fq in ("ciprofloxacin", "norfloxacin", "levofloxacin"):
        _pair(_antacid, _fq, "moderate", "absorption_chelation",
              "Polyvalent cations (antacid/iron/calcium) chelate fluoroquinolones and reduce antibiotic absorption.",
              "Clinician/pharmacist to consider separating administration per product label.",
              "Review infection response.")
for _maoi in ("phenelzine", "tranylcypromine", "isocarboxazid", "linezolid"):
    _pair("phenylephrine", _maoi, "major", "ddinter_pair",
          "Sympathomimetic decongestant with MAOI activity can precipitate hypertensive crisis.",
          "Clinician to consider avoiding phenylephrine-containing cold combinations; consider non-sympathomimetic alternatives.",
          "Consider blood-pressure review.")
_pair("bromhexine", "codeine", "moderate", "ddinter_pair",
      "Bromhexine product labelling advises against combining with codeine (impaired secretion clearance / additive cough suppression).",
      "Clinician to review whether both expectorant and antitussive are needed.",
      "Review cough/respiratory status.")
for _beta2 in ("salbutamol", "levosalbutamol"):
    for _bb in ("propranolol", "timolol", "sotalol"):
        _pair(_beta2, _bb, "moderate", "ddinter_pair",
              "Non-selective beta-blockade can antagonise bronchodilator effect and worsen bronchospasm.",
              "Clinician to review beta-blocker selectivity and asthma/COPD control.",
              "Review respiratory symptoms and inhaler use.")
for _raas in ("telmisartan", "losartan", "lisinopril", "enalapril", "ramipril"):
    for _ksparing in ("spironolactone", "eplerenone", "amiloride", "triamterene"):
        _pair(_raas, _ksparing, "moderate", "hyperkalaemia",
              "ARB/ACE inhibitor plus potassium-sparing diuretic raises hyperkalaemia and renal-deterioration risk, especially with CKD/dehydration.",
              "Clinician to consider potassium/creatinine monitoring after start or dose change and review potassium supplements/salt substitutes.",
              "Consider potassium and creatinine within ~1 week of change.")
_pair("spironolactone", "trimethoprim", "major", "hyperkalaemia",
      "Trimethoprim plus spironolactone can cause severe hyperkalaemia, especially in older patients or CKD.",
      "Clinician to consider alternative antibiotic or close potassium monitoring.",
      "Consider potassium and creatinine promptly.")


SYNDROME_TITLES = {
    "triple_whammy_aki": "Triple Whammy - acute kidney injury risk (ARB/ACE + diuretic + NSAID)",
    "gi_bleed": "GI bleed risk (aspirin + oral NSAID)",
    "triple_bleed": "Triple bleed risk (anticoagulant + antiplatelet + NSAID)",
    "bleed_antithrombotic": "Major bleeding risk (antithrombotic combination)",
    "serotonin_syndrome": "Serotonin syndrome risk (multiple serotonergic agents)",
    "dual_qt": "QT prolongation risk (multiple QT-prolonging agents)",
    "hypoglycaemia": "Hypoglycaemia risk combination",
    "renal_bp_blunting": "Renal / blood-pressure blunting (NSAID with ARB/diuretic)",
    "glycaemic_interference": "Glycaemic interference",
    "digoxin_toxicity": "Digoxin toxicity risk",
    "mtx_toxicity": "Methotrexate toxicity risk",
    "absorption_chelation": "Absorption / chelation interaction",
    "duplication": "Hidden salt duplication",
    "lab_drift": "Lab-drift alert (same drugs, changed labs)",
    "ddinter_pair": "Drug-drug interaction (database pair)",
    "lithium_toxicity": "Lithium toxicity risk (reduced lithium clearance)",
    "sedative_burden": "Sedative burden (multiple sedating agents)",
    "hyperkalaemia": "Hyperkalaemia risk combination",
}
