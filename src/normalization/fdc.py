"""Indian brand/FDC decomposition + INN<->USAN normalizer (Avishkaar v2).

Salt resolution order (EXECUTION.md contract):
  data/indian_fdc_map.json (Manasa's 100-brand map) MERGED OVER
  data/demo_fdc_seed.json (plan demo brands only, fixture-labelled):
  Manasa's entry wins per-brand, seed fills gaps, source labelled per brand.

Offline and deterministic by design: no RxNorm/openFDA/LLM calls in this
path. An unmapped name is UNMAPPED, never fuzzy-renamed into a known drug.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = BASE_DIR / "data"

# INN <-> USAN / DDInter-name bridges. Canonical internal name = INN.
INN_USAN_BRIDGE = {
    "paracetamol": "acetaminophen",
    "acetaminophen": "paracetamol",
    "aspirin": "acetylsalicylic acid",
    "acetylsalicylic acid": "aspirin",
    "adrenaline": "epinephrine",
    "epinephrine": "adrenaline",
    "frusemide": "furosemide",
    "furosemide": "frusemide",
    "glyceryl trinitrate": "nitroglycerin",
    "nitroglycerin": "glyceryl trinitrate",
    # DDInter-vocabulary bridges (audit-01 P0-1): canonical INN -> DDInter name
    "lithium": "lithium carbonate",
    "lithium carbonate": "lithium",
    "glibenclamide": "glyburide",
    "glyburide": "glibenclamide",
    "ciclosporin": "cyclosporine",
    "cyclosporine": "ciclosporin",
    "valproate": "valproic acid",
    "valproic acid": "valproate",
    "lignocaine": "lidocaine",
    "lidocaine": "lignocaine",
    "salbutamol": "albuterol",
    "albuterol": "salbutamol",
    # DDInter vocabulary measured 23 Dec 2026: no plain "ferrous sulfate"
    # row; the loaded name is "ferrous sulfate anhydrous".
    "ferrous sulfate": "ferrous sulfate anhydrous",
    "ferrous sulphate": "ferrous sulfate anhydrous",
    "ferrous sulfate anhydrous": "ferrous sulfate",
    "rifampicin": "rifampin",
    "rifampin": "rifampicin",
    "aciclovir": "acyclovir",
    "acyclovir": "aciclovir",
    "pethidine": "meperidine",
    "meperidine": "pethidine",
}
_CANONICAL = {
    "acetaminophen": "paracetamol",
    "acetylsalicylic acid": "aspirin",
    "epinephrine": "adrenaline",
    "furosemide": "frusemide",
    "nitroglycerin": "glyceryl trinitrate",
    "lithium carbonate": "lithium",
    "glyburide": "glibenclamide",
    "cyclosporine": "ciclosporin",
    "valproic acid": "valproate",
    "lidocaine": "lignocaine",
    "albuterol": "salbutamol",
    "ferrous sulfate anhydrous": "ferrous sulfate",
    "ferrous sulphate": "ferrous sulfate",
    "rifampin": "rifampicin",
    "acyclovir": "aciclovir",
    "meperidine": "pethidine",
}

# AYUSH / herbal inputs: recognised as a category, explicitly NOT assessed.
# No AYUSH interaction checking is claimed until a curated herb map with
# provenance lands (reaudit-01 P2-7). These must never resolve to a salt.
AYUSH_INPUTS = {
    "ashwagandha", "withania somnifera", "giloy", "guduchi", "brahmi",
    "bacopa", "shatavari", "triphala", "neem", "tulsi", "amla", "amalaki",
    "guggulu", "boswellia", "shallaki", "arjuna", "punarnava", "karela",
    "bitter gourd", "methi", "fenugreek", "jamun", "vijaysar",
    "daruharidra", "berberine", "curcumin", "turmeric", "haldi",
    "shilajit", "safed musli", "gokshura", "kaunch", "mucuna",
    "ashoka", "lodhra", "manjistha", "haritaki", "bibhitaki",
    "chyawanprash", "ayurvedic", "ayush", "herbal supplement",
}

# Known salts the engine can reason about by class even when they arrive as
# bare salt names (sandbox). Presence here means "recognised salt", NOT
# "pair assessed" - pair assessment still needs DDInter/overlay coverage.
# Classes drive triad / never-collapse / lab rules. Clinician-review-pending
# overlay knowledge; provenance is badged as such in engine output.
KNOWN_SALTS: dict[str, dict[str, Any]] = {
    # demo salts
    "telmisartan": {"atc": "C09CA07", "classes": ["arb", "antihypertensive"]},
    "hydrochlorothiazide": {"atc": "C03AA03", "classes": ["thiazide_diuretic", "diuretic"]},
    "glimepiride": {"atc": "A10BB12", "classes": ["sulfonylurea", "hypoglycaemia_risk"]},
    "metformin": {"atc": "A10BA02", "classes": ["biguanide", "lab_dependent_egfr"]},
    "atorvastatin": {"atc": "C10AA05", "classes": ["statin"]},
    "aspirin": {"atc": "B01AC06", "classes": ["antiplatelet", "salicylate"]},
    "aceclofenac": {"atc": "M01AB16", "classes": ["nsaid", "cumulative_toxicity"]},
    "paracetamol": {"atc": "N02BE01", "classes": ["analgesic_antipyretic", "cumulative_toxicity"]},
    "ibuprofen": {"atc": "M01AE01", "classes": ["nsaid", "cumulative_toxicity"]},
    "mefenamic acid": {"atc": "M01AG01", "classes": ["nsaid", "cumulative_toxicity"]},
    "dicyclomine": {"atc": "A03AA07", "classes": ["anticholinergic"]},
    "acenocoumarol": {"atc": "B01AA07", "classes": ["coumarin_vka", "anticoagulant", "nti_high_alert", "lab_dependent_inr"]},
    "diclofenac": {"atc": "M01AB05", "classes": ["nsaid", "cumulative_toxicity"]},
    "calcium carbonate": {"atc": "A12AA04", "classes": ["calcium_supplement"]},
    "cholecalciferol": {"atc": "A11CC05", "classes": ["vitamin_d"]},
    # sandbox / triad / never-collapse salts
    "digoxin": {"atc": "C01AA05", "classes": ["nti_high_alert", "lab_dependent_egfr", "lab_dependent_potassium"]},
    "amiodarone": {"atc": "C01BD01", "classes": ["antiarrhythmic", "qt_prolonging"]},
    "lisinopril": {"atc": "C09AA03", "classes": ["ace_inhibitor", "antihypertensive"]},
    "warfarin": {"atc": "B01AA03", "classes": ["coumarin_vka", "anticoagulant", "nti_high_alert", "lab_dependent_inr"]},
    "clopidogrel": {"atc": "B01AC04", "classes": ["antiplatelet"]},
    "methotrexate": {"atc": "L01BA01", "classes": ["nti_high_alert", "cumulative_toxicity", "lab_dependent_egfr"]},
    "lithium": {"atc": "N05AN01", "classes": ["nti_high_alert", "lab_dependent_egfr"]},
    "phenytoin": {"atc": "N03AB02", "classes": ["nti_high_alert"]},
    "carbamazepine": {"atc": "N03AF01", "classes": ["nti_high_alert"]},
    "valproate": {"atc": "N03AG01", "classes": ["nti_high_alert"]},
    "valproic acid": {"atc": "N03AG01", "classes": ["nti_high_alert"]},
    "theophylline": {"atc": "R03DA04", "classes": ["nti_high_alert"]},
    "levothyroxine": {"atc": "H03AA01", "classes": ["nti_high_alert"]},
    "tacrolimus": {"atc": "L04AD02", "classes": ["nti_high_alert"]},
    "ciclosporin": {"atc": "L04AD01", "classes": ["nti_high_alert"]},
    "cyclosporine": {"atc": "L04AD01", "classes": ["nti_high_alert"]},
    "vancomycin": {"atc": "J01XA01", "classes": ["nti_high_alert", "lab_dependent_egfr"]},
    "gentamicin": {"atc": "J01GB03", "classes": ["aminoglycoside", "nti_high_alert", "lab_dependent_egfr"]},
    "amikacin": {"atc": "J01GB06", "classes": ["aminoglycoside", "nti_high_alert", "lab_dependent_egfr"]},
    "naproxen": {"atc": "M01AE02", "classes": ["nsaid", "cumulative_toxicity"]},
    "ketorolac": {"atc": "M01AB15", "classes": ["nsaid", "cumulative_toxicity"]},
    "etoricoxib": {"atc": "M01AH05", "classes": ["nsaid", "cox2_inhibitor", "cumulative_toxicity"]},
    "losartan": {"atc": "C09CA01", "classes": ["arb", "antihypertensive"]},
    "enalapril": {"atc": "C09AA02", "classes": ["ace_inhibitor", "antihypertensive"]},
    "ramipril": {"atc": "C09AA05", "classes": ["ace_inhibitor", "antihypertensive"]},
    "furosemide": {"atc": "C03CA01", "classes": ["loop_diuretic", "diuretic"]},
    "frusemide": {"atc": "C03CA01", "classes": ["loop_diuretic", "diuretic"]},
    "spironolactone": {"atc": "C03DA01", "classes": ["potassium_sparing_diuretic", "diuretic", "lab_dependent_potassium"]},
    "amlodipine": {"atc": "C08CA01", "classes": ["calcium_channel_blocker", "antihypertensive"]},
    "metoprolol": {"atc": "C07AB02", "classes": ["beta_blocker"]},
    "glibenclamide": {"atc": "A10BB01", "classes": ["sulfonylurea", "hypoglycaemia_risk"]},
    "gliclazide": {"atc": "A10BB09", "classes": ["sulfonylurea", "hypoglycaemia_risk"]},
    "insulin": {"atc": "A10AB01", "classes": ["hypoglycaemia_risk"]},
    "linagliptin": {"atc": "A10BH05", "classes": ["dpp4_inhibitor", "antidiabetic"]},
    "omeprazole": {"atc": "A02BC01", "classes": ["ppi"]},
    "pantoprazole": {"atc": "A02BC02", "classes": ["ppi"]},
    "trimethoprim": {"atc": "J01EA01", "classes": ["lab_dependent_potassium", "lab_dependent_egfr"]},
    "sulfamethoxazole": {"atc": "J01EC01", "classes": ["sulfonamide"]},
    # serotonergic
    "sertraline": {"atc": "N06AB06", "classes": ["ssri", "serotonergic"]},
    "fluoxetine": {"atc": "N06AB03", "classes": ["ssri", "serotonergic"]},
    "escitalopram": {"atc": "N06AB10", "classes": ["ssri", "serotonergic", "qt_prolonging"]},
    "paroxetine": {"atc": "N06AB05", "classes": ["ssri", "serotonergic"]},
    "citalopram": {"atc": "N06AB04", "classes": ["ssri", "serotonergic", "qt_prolonging"]},
    "venlafaxine": {"atc": "N06AX16", "classes": ["snri", "serotonergic"]},
    "duloxetine": {"atc": "N06AX21", "classes": ["snri", "serotonergic"]},
    "tramadol": {"atc": "N02AX02", "classes": ["opioid", "serotonergic"]},
    "linezolid": {"atc": "J01XX08", "classes": ["maoi_activity", "serotonergic"]},
    "sumatriptan": {"atc": "N02CC01", "classes": ["triptan", "serotonergic"]},
    "amitriptyline": {"atc": "N06AA09", "classes": ["tricyclic", "serotonergic", "qt_prolonging"]},
    # QT prolonging
    "ciprofloxacin": {"atc": "J01MA02", "classes": ["fluoroquinolone", "qt_prolonging"]},
    "levofloxacin": {"atc": "J01MA12", "classes": ["fluoroquinolone", "qt_prolonging"]},
    "azithromycin": {"atc": "J01FA10", "classes": ["macrolide", "qt_prolonging"]},
    "clarithromycin": {"atc": "J01FA09", "classes": ["macrolide", "qt_prolonging"]},
    "ondansetron": {"atc": "A04AA01", "classes": ["qt_prolonging"]},
    "haloperidol": {"atc": "N05AD01", "classes": ["antipsychotic", "qt_prolonging"]},
    "domperidone": {"atc": "A03FA03", "classes": ["qt_prolonging"]},
    "sotalol": {"atc": "C07AA07", "classes": ["beta_blocker", "qt_prolonging", "nti_high_alert"]},
    "simvastatin": {"atc": "C10AA01", "classes": ["statin"]},
    "rosuvastatin": {"atc": "C10AA07", "classes": ["statin"]},
    "adrenaline": {"atc": "C01CA24", "classes": ["sympathomimetic"]},
    "salbutamol": {"atc": "R03AC02", "classes": ["beta2_agonist"]},
    "lignocaine": {"atc": "C01BB01", "classes": ["local_anaesthetic", "antiarrhythmic"]},
}


# Reaudit-01 P1-1 expansion. Every name below was verified present in the
# loaded DDInter vocabulary (1,971 names, 234,981 pairs, measured
# 23 Dec 2026) except the explicitly noted combination/iron entries whose
# components/DDInter names are present. Classes are overlay knowledge,
# clinician-review-pending; pair grades still come from DDInter/overlay.
KNOWN_SALTS.update({
    # textbook majors named in reaudit-01 P1-1
    "fluconazole": {"atc": "J02AC01", "classes": ["azole_antifungal", "qt_prolonging", "cyp_inhibitor"]},
    "ketoconazole": {"atc": "J02AB02", "classes": ["azole_antifungal", "qt_prolonging", "cyp3a4_inhibitor"]},
    "itraconazole": {"atc": "J02AC02", "classes": ["azole_antifungal", "qt_prolonging", "cyp3a4_inhibitor"]},
    "voriconazole": {"atc": "J02AC03", "classes": ["azole_antifungal", "qt_prolonging", "cyp_inhibitor"]},
    "posaconazole": {"atc": "J02AC04", "classes": ["azole_antifungal", "qt_prolonging", "cyp3a4_inhibitor"]},
    "meropenem": {"atc": "J01DH02", "classes": ["carbapenem", "antibiotic", "lab_dependent_egfr"]},
    "verapamil": {"atc": "C08DA01", "classes": ["calcium_channel_blocker", "antiarrhythmic", "cyp3a4_inhibitor", "antihypertensive"]},
    "diltiazem": {"atc": "C08DB01", "classes": ["calcium_channel_blocker", "antiarrhythmic", "cyp3a4_inhibitor"]},
    "nifedipine": {"atc": "C08CA05", "classes": ["calcium_channel_blocker", "antihypertensive"]},
    "propranolol": {"atc": "C07AA05", "classes": ["beta_blocker", "nonselective_beta_blocker"]},
    "bisoprolol": {"atc": "C07AB07", "classes": ["beta_blocker"]},
    "atenolol": {"atc": "C07AB03", "classes": ["beta_blocker", "lab_dependent_egfr"]},
    "carvedilol": {"atc": "C07AG02", "classes": ["beta_blocker"]},
    "timolol": {"atc": "S01ED01", "classes": ["beta_blocker"]},
    "ferrous sulfate": {"atc": "B03AA07", "classes": ["iron_supplement", "chelation"]},
    "ferrous fumarate": {"atc": "B03AA02", "classes": ["iron_supplement", "chelation"]},
    "ferrous gluconate": {"atc": "B03AA03", "classes": ["iron_supplement", "chelation"]},
    "iron": {"atc": "B03AA07", "classes": ["iron_supplement", "chelation"]},
    "phenelzine": {"atc": "N06AF03", "classes": ["maoi", "maoi_activity", "serotonergic", "nti_high_alert"]},
    "tranylcypromine": {"atc": "N06AF04", "classes": ["maoi", "maoi_activity", "serotonergic", "nti_high_alert"]},
    "isocarboxazid": {"atc": "N06AF01", "classes": ["maoi", "maoi_activity", "serotonergic", "nti_high_alert"]},
    "selegiline": {"atc": "N04BD01", "classes": ["maoi_activity", "serotonergic"]},
    "rasagiline": {"atc": "N04BD02", "classes": ["maoi_activity", "serotonergic"]},
    "safinamide": {"atc": "N04BD03", "classes": ["maoi_activity", "serotonergic"]},
    "lamotrigine": {"atc": "N03AX09", "classes": ["antiepileptic"]},
    "methadone": {"atc": "N07BC02", "classes": ["opioid", "qt_prolonging", "serotonergic", "nti_high_alert"]},
    "hydroxychloroquine": {"atc": "P01BA02", "classes": ["antimalarial", "dmard", "qt_prolonging"]},
    "apomorphine": {"atc": "N04BC07", "classes": ["dopamine_agonist", "qt_prolonging"]},
    "gabapentin": {"atc": "N02BF01", "classes": ["gabapentinoid", "sedative", "lab_dependent_egfr"]},
    "pregabalin": {"atc": "N02BF02", "classes": ["gabapentinoid", "sedative", "lab_dependent_egfr"]},
    # antiarrhythmics / cardiac high-alert
    "flecainide": {"atc": "C01BC04", "classes": ["antiarrhythmic", "nti_high_alert"]},
    "propafenone": {"atc": "C01BC03", "classes": ["antiarrhythmic", "beta_blocker"]},
    "dronedarone": {"atc": "C01BD07", "classes": ["antiarrhythmic", "qt_prolonging"]},
    "quinidine": {"atc": "C01BA01", "classes": ["antiarrhythmic", "qt_prolonging", "nti_high_alert"]},
    "procainamide": {"atc": "C01BA02", "classes": ["antiarrhythmic", "qt_prolonging", "nti_high_alert"]},
    "disopyramide": {"atc": "C01BA03", "classes": ["antiarrhythmic", "qt_prolonging", "anticholinergic"]},
    "mexiletine": {"atc": "C01BB02", "classes": ["antiarrhythmic"]},
    "ivabradine": {"atc": "C01EB17", "classes": ["heart_rate_lowering"]},
    "clonidine": {"atc": "C02AC01", "classes": ["antihypertensive", "sedative"]},
    # antiepileptics / psychotropics
    "phenobarbital": {"atc": "N03AA02", "classes": ["antiepileptic", "sedative", "cyp_inducer"]},
    "primidone": {"atc": "N03AA03", "classes": ["antiepileptic", "sedative"]},
    "ethosuximide": {"atc": "N03AD01", "classes": ["antiepileptic"]},
    "topiramate": {"atc": "N03AX11", "classes": ["antiepileptic"]},
    "levetiracetam": {"atc": "N03AX14", "classes": ["antiepileptic", "lab_dependent_egfr"]},
    "zonisamide": {"atc": "N03AX15", "classes": ["antiepileptic"]},
    "lacosamide": {"atc": "N03AX18", "classes": ["antiepileptic"]},
    "clozapine": {"atc": "N05AH02", "classes": ["antipsychotic", "qt_prolonging", "nti_high_alert"]},
    "olanzapine": {"atc": "N05AH03", "classes": ["antipsychotic", "sedative"]},
    "risperidone": {"atc": "N05AX08", "classes": ["antipsychotic", "qt_prolonging"]},
    "quetiapine": {"atc": "N05AH04", "classes": ["antipsychotic", "qt_prolonging", "sedative"]},
    "aripiprazole": {"atc": "N05AX12", "classes": ["antipsychotic"]},
    "chlorpromazine": {"atc": "N05AA01", "classes": ["antipsychotic", "qt_prolonging", "sedative"]},
    "pimozide": {"atc": "N05AG02", "classes": ["antipsychotic", "qt_prolonging", "nti_high_alert"]},
    "droperidol": {"atc": "N05AD08", "classes": ["antipsychotic", "qt_prolonging"]},
    "metoclopramide": {"atc": "A03FA01", "classes": ["dopamine_antagonist", "qt_prolonging"]},
    "promethazine": {"atc": "R06AD02", "classes": ["antihistamine", "qt_prolonging", "sedative", "anticholinergic"]},
    "hydroxyzine": {"atc": "N05BB01", "classes": ["antihistamine", "qt_prolonging", "sedative"]},
    # anti-infectives
    "amoxicillin": {"atc": "J01CA04", "classes": ["antibiotic", "penicillin"]},
    "ampicillin": {"atc": "J01CA01", "classes": ["antibiotic", "penicillin"]},
    "cefixime": {"atc": "J01DD08", "classes": ["antibiotic", "cephalosporin"]},
    "cefuroxime": {"atc": "J01DC02", "classes": ["antibiotic", "cephalosporin"]},
    "ceftriaxone": {"atc": "J01DD04", "classes": ["antibiotic", "cephalosporin"]},
    "ceftazidime": {"atc": "J01DD02", "classes": ["antibiotic", "cephalosporin"]},
    "cefepime": {"atc": "J01DE01", "classes": ["antibiotic", "cephalosporin", "lab_dependent_egfr"]},
    "piperacillin": {"atc": "J01CA12", "classes": ["antibiotic", "penicillin"]},
    "tazobactam": {"atc": "J01CG02", "classes": ["beta_lactamase_inhibitor"]},
    "tobramycin": {"atc": "J01GB01", "classes": ["aminoglycoside", "nti_high_alert", "lab_dependent_egfr"]},
    "tigecycline": {"atc": "J01AA12", "classes": ["antibiotic", "tetracycline"]},
    "doxycycline": {"atc": "J01AA02", "classes": ["antibiotic", "tetracycline", "chelation"]},
    "tetracycline": {"atc": "J01AA07", "classes": ["antibiotic", "tetracycline", "chelation"]},
    "chloramphenicol": {"atc": "J01BA01", "classes": ["antibiotic", "nti_high_alert", "cumulative_toxicity"]},
    "nitrofurantoin": {"atc": "J01XE01", "classes": ["antibiotic", "lab_dependent_egfr"]},
    "isoniazid": {"atc": "J04AC01", "classes": ["antitubercular", "cyp_inhibitor"]},
    "rifampicin": {"atc": "J04AB02", "classes": ["antitubercular", "cyp_inducer"]},
    "pyrazinamide": {"atc": "J04AK01", "classes": ["antitubercular"]},
    "ethambutol": {"atc": "J04AK02", "classes": ["antitubercular", "lab_dependent_egfr"]},
    "dapsone": {"atc": "J04BA02", "classes": ["antileprotic"]},
    "aciclovir": {"atc": "J05AB01", "classes": ["antiviral", "lab_dependent_egfr"]},
    "valaciclovir": {"atc": "J05AB11", "classes": ["antiviral", "lab_dependent_egfr"]},
    "ganciclovir": {"atc": "J05AB06", "classes": ["antiviral", "nti_high_alert", "lab_dependent_egfr"]},
    "valganciclovir": {"atc": "J05AB14", "classes": ["antiviral", "nti_high_alert", "lab_dependent_egfr"]},
    "ritonavir": {"atc": "J05AE03", "classes": ["antiretroviral", "cyp3a4_inhibitor"]},
    "cobicistat": {"atc": "V03AX03", "classes": ["cyp3a4_inhibitor"]},
    "efavirenz": {"atc": "J05AG03", "classes": ["antiretroviral", "cyp_inducer", "qt_prolonging"]},
    "dolutegravir": {"atc": "J05AJ03", "classes": ["antiretroviral", "chelation"]},
    "sofosbuvir": {"atc": "J05AP08", "classes": ["antiviral"]},
    "ribavirin": {"atc": "J05AP01", "classes": ["antiviral", "nti_high_alert"]},
    # immunosuppressants / cytotoxics (high-alert)
    "sirolimus": {"atc": "L04AH01", "classes": ["immunosuppressant", "nti_high_alert"]},
    "everolimus": {"atc": "L04AH02", "classes": ["immunosuppressant", "nti_high_alert"]},
    "azathioprine": {"atc": "L04AX01", "classes": ["immunosuppressant", "cumulative_toxicity"]},
    "mercaptopurine": {"atc": "L01BB02", "classes": ["cytotoxic", "cumulative_toxicity", "nti_high_alert"]},
    "leflunomide": {"atc": "L04AK01", "classes": ["dmard", "cumulative_toxicity"]},
    "sulfasalazine": {"atc": "A07EC01", "classes": ["dmard", "sulfonamide"]},
    "fluorouracil": {"atc": "L01BC02", "classes": ["cytotoxic", "cumulative_toxicity", "nti_high_alert"]},
    "capecitabine": {"atc": "L01BC06", "classes": ["cytotoxic", "cumulative_toxicity", "lab_dependent_egfr"]},
    "cytarabine": {"atc": "L01BC01", "classes": ["cytotoxic", "cumulative_toxicity"]},
    "doxorubicin": {"atc": "L01DB01", "classes": ["cytotoxic", "cumulative_toxicity", "qt_prolonging"]},
    "cisplatin": {"atc": "L01XA01", "classes": ["cytotoxic", "cumulative_toxicity", "lab_dependent_egfr"]},
    "carboplatin": {"atc": "L01XA02", "classes": ["cytotoxic", "cumulative_toxicity", "lab_dependent_egfr"]},
    "cyclophosphamide": {"atc": "L01AA01", "classes": ["cytotoxic", "cumulative_toxicity"]},
    "hydroxyurea": {"atc": "L01XX05", "classes": ["cytotoxic", "cumulative_toxicity"]},
    "imatinib": {"atc": "L01EA01", "classes": ["tyrosine_kinase_inhibitor"]},
    # antithrombotics
    "apixaban": {"atc": "B01AF02", "classes": ["anticoagulant", "doac", "lab_dependent_egfr"]},
    "rivaroxaban": {"atc": "B01AF01", "classes": ["anticoagulant", "doac", "lab_dependent_egfr"]},
    "edoxaban": {"atc": "B01AF03", "classes": ["anticoagulant", "doac", "lab_dependent_egfr"]},
    "heparin": {"atc": "B01AB01", "classes": ["anticoagulant", "nti_high_alert"]},
    "enoxaparin": {"atc": "B01AB05", "classes": ["anticoagulant", "lab_dependent_egfr"]},
    "dalteparin": {"atc": "B01AB04", "classes": ["anticoagulant"]},
    "fondaparinux": {"atc": "B01AX05", "classes": ["anticoagulant", "lab_dependent_egfr"]},
    "ticagrelor": {"atc": "B01AC24", "classes": ["antiplatelet"]},
    "prasugrel": {"atc": "B01AC22", "classes": ["antiplatelet"]},
    "cilostazol": {"atc": "B01AC23", "classes": ["antiplatelet"]},
    "dipyridamole": {"atc": "B01AC07", "classes": ["antiplatelet"]},
    "alteplase": {"atc": "B01AD02", "classes": ["thrombolytic", "nti_high_alert"]},
    "tenecteplase": {"atc": "B01AD11", "classes": ["thrombolytic", "nti_high_alert"]},
    # metabolic / endocrine
    "pitavastatin": {"atc": "C10AA08", "classes": ["statin"]},
    "pravastatin": {"atc": "C10AA03", "classes": ["statin"]},
    "ezetimibe": {"atc": "C10AX09", "classes": ["lipid_lowering"]},
    "fenofibrate": {"atc": "C10AB05", "classes": ["fibrate", "lab_dependent_egfr"]},
    "gemfibrozil": {"atc": "C10AB04", "classes": ["fibrate"]},
    "sitagliptin": {"atc": "A10BH01", "classes": ["dpp4_inhibitor", "antidiabetic"]},
    "empagliflozin": {"atc": "A10BK03", "classes": ["sglt2_inhibitor", "antidiabetic", "lab_dependent_egfr"]},
    "dapagliflozin": {"atc": "A10BK01", "classes": ["sglt2_inhibitor", "antidiabetic", "lab_dependent_egfr"]},
    "canagliflozin": {"atc": "A10BK02", "classes": ["sglt2_inhibitor", "antidiabetic", "lab_dependent_egfr"]},
    "semaglutide": {"atc": "A10BJ06", "classes": ["glp1_agonist", "antidiabetic"]},
    "dulaglutide": {"atc": "A10BJ05", "classes": ["glp1_agonist", "antidiabetic"]},
    "liraglutide": {"atc": "A10BJ02", "classes": ["glp1_agonist", "antidiabetic"]},
    "repaglinide": {"atc": "A10BX02", "classes": ["hypoglycaemia_risk", "antidiabetic"]},
    "pioglitazone": {"atc": "A10BG03", "classes": ["thiazolidinedione", "antidiabetic"]},
    "acarbose": {"atc": "A10BF01", "classes": ["antidiabetic"]},
    "glipizide": {"atc": "A10BB07", "classes": ["sulfonylurea", "hypoglycaemia_risk"]},
    "liothyronine": {"atc": "H03AA02", "classes": ["thyroid_hormone", "nti_high_alert"]},
    "methimazole": {"atc": "H03BB02", "classes": ["antithyroid"]},
    "propylthiouracil": {"atc": "H03BA02", "classes": ["antithyroid"]},
    "hydrocortisone": {"atc": "H02AB09", "classes": ["corticosteroid"]},
    "prednisolone": {"atc": "H02AB06", "classes": ["corticosteroid"]},
    "prednisone": {"atc": "H02AB07", "classes": ["corticosteroid"]},
    "methylprednisolone": {"atc": "H02AB04", "classes": ["corticosteroid"]},
    "dexamethasone": {"atc": "H02AB02", "classes": ["corticosteroid", "cyp_inducer"]},
    "betamethasone": {"atc": "H02AB01", "classes": ["corticosteroid"]},
    "fludrocortisone": {"atc": "H02AA02", "classes": ["corticosteroid", "lab_dependent_potassium"]},
    "estradiol": {"atc": "G03CA03", "classes": ["estrogen"]},
    "ethinylestradiol": {"atc": "G03CA01", "classes": ["estrogen", "thrombosis_risk"]},
    "levonorgestrel": {"atc": "G03AC03", "classes": ["progestogen"]},
    "finasteride": {"atc": "G04CB01", "classes": ["five_alpha_reductase_inhibitor"]},
    "dutasteride": {"atc": "G04CB02", "classes": ["five_alpha_reductase_inhibitor"]},
    "eplerenone": {"atc": "C03DA04", "classes": ["potassium_sparing_diuretic", "diuretic", "lab_dependent_potassium"]},
    "amiloride": {"atc": "C03DB01", "classes": ["potassium_sparing_diuretic", "diuretic", "lab_dependent_potassium"]},
    "triamterene": {"atc": "C03DB02", "classes": ["potassium_sparing_diuretic", "diuretic", "lab_dependent_potassium"]},
    "acetazolamide": {"atc": "S01EC01", "classes": ["carbonic_anhydrase_inhibitor", "diuretic"]},
    # opioids / neuro
    "morphine": {"atc": "N02AA01", "classes": ["opioid", "sedative"]},
    "codeine": {"atc": "N02AA59", "classes": ["opioid", "sedative"]},
    "oxycodone": {"atc": "N02AA05", "classes": ["opioid", "sedative"]},
    "hydrocodone": {"atc": None, "classes": ["opioid", "sedative"]},
    "hydromorphone": {"atc": "N02AA03", "classes": ["opioid", "sedative"]},
    "fentanyl": {"atc": "N02AB03", "classes": ["opioid", "sedative", "serotonergic"]},
    "pethidine": {"atc": "N02AB02", "classes": ["opioid", "serotonergic", "nti_high_alert"]},
    "tapentadol": {"atc": "N02AX06", "classes": ["opioid", "serotonergic", "sedative"]},
    "buprenorphine": {"atc": "N02AE01", "classes": ["opioid", "sedative", "qt_prolonging"]},
    "naloxone": {"atc": "V03AB15", "classes": ["opioid_antagonist"]},
    "naltrexone": {"atc": "N07BB04", "classes": ["opioid_antagonist"]},
    "dextromethorphan": {"atc": "R05DA09", "classes": ["antitussive", "serotonergic"]},
    "levodopa": {"atc": "N04BA01", "classes": ["antiparkinsonian"]},
    "carbidopa": {"atc": "N04BA02", "classes": ["dopa_decarboxylase_inhibitor"]},
    "ropinirole": {"atc": "N04BC04", "classes": ["dopamine_agonist"]},
    "pramipexole": {"atc": "N04BC05", "classes": ["dopamine_agonist", "lab_dependent_egfr"]},
    "entacapone": {"atc": "N04BX02", "classes": ["comt_inhibitor"]},
    "amantadine": {"atc": "N04BB01", "classes": ["antiparkinsonian", "qt_prolonging"]},
    "donepezil": {"atc": "N06DA02", "classes": ["cholinesterase_inhibitor"]},
    "rivastigmine": {"atc": "N06DA03", "classes": ["cholinesterase_inhibitor"]},
    "galantamine": {"atc": "N06DA04", "classes": ["cholinesterase_inhibitor"]},
    "memantine": {"atc": "N06DX01", "classes": ["antidementia", "lab_dependent_egfr"]},
    "atropine": {"atc": "A03BA01", "classes": ["anticholinergic"]},
    "scopolamine": {"atc": "A04AD01", "classes": ["anticholinergic"]},
    # respiratory / allergy / GI common generics
    "levocetirizine": {"atc": "R06AE09", "classes": ["antihistamine"]},
    "cetirizine": {"atc": "R06AE07", "classes": ["antihistamine"]},
    "loratadine": {"atc": "R06AX13", "classes": ["antihistamine"]},
    "fexofenadine": {"atc": "R06AX26", "classes": ["antihistamine"]},
    "montelukast": {"atc": "R03DC03", "classes": ["leukotriene_antagonist"]},
    "levosalbutamol": {"atc": "R03AC02", "classes": ["beta2_agonist"]},
    "salmeterol": {"atc": "R03AC12", "classes": ["beta2_agonist"]},
    "formoterol": {"atc": "R03AC13", "classes": ["beta2_agonist"]},
    "tiotropium": {"atc": "R03BB04", "classes": ["anticholinergic", "inhaled"]},
    "ipratropium": {"atc": "R03BB01", "classes": ["anticholinergic", "inhaled"]},
    "budesonide": {"atc": "R03BA02", "classes": ["corticosteroid", "inhaled"]},
    "fluticasone": {"atc": "R03BA05", "classes": ["corticosteroid", "inhaled"]},
    "meloxicam": {"atc": "M01AC06", "classes": ["nsaid", "cumulative_toxicity"]},
    "piroxicam": {"atc": "M01AC01", "classes": ["nsaid", "cumulative_toxicity"]},
    "indomethacin": {"atc": "M01AB01", "classes": ["nsaid", "cumulative_toxicity"]},
    "celecoxib": {"atc": "M01AH01", "classes": ["nsaid", "cox2_inhibitor", "cumulative_toxicity"]},
    "caffeine": {"atc": "N06BC01", "classes": ["stimulant"]},
    "serratiopeptidase": {"atc": None, "classes": ["proteolytic_enzyme"]},
})


# Lane B (2026-12-25) top-Indian-brand coverage expansion. Classes are
# overlay knowledge, clinician-review-pending; ATC omitted (None) where
# not certain rather than guessed. Pair grades still require a DDInter /
# curated-overlay row - presence here is recognition, never safety.
KNOWN_SALTS.update({
    "diphenhydramine": {"atc": "R06AA02", "classes": ["antihistamine", "sedative", "anticholinergic"]},
    "chlorpheniramine": {"atc": "R06AB04", "classes": ["antihistamine", "sedative", "anticholinergic"]},
    "phenylephrine": {"atc": "R01BA03", "classes": ["decongestant", "sympathomimetic"]},
    "ranitidine": {"atc": "A02BA02", "classes": ["h2_blocker"]},
    "norfloxacin": {"atc": "J01MA06", "classes": ["antibiotic", "fluoroquinolone", "qt_prolonging", "chelation"]},
    "metronidazole": {"atc": "J01XD01", "classes": ["antibiotic", "antiprotozoal", "alcohol_interaction"]},
    "albendazole": {"atc": "P02CA03", "classes": ["anthelmintic"]},
    "folic acid": {"atc": "B03BB01", "classes": ["vitamin_supplement", "folate"]},
    "ascorbic acid": {"atc": "A11GA01", "classes": ["vitamin_supplement", "vitamin_c"]},
    "ambroxol": {"atc": "R05CB06", "classes": ["mucolytic"]},
    "bromhexine": {"atc": "R05CB02", "classes": ["mucolytic"]},
    "guaifenesin": {"atc": "R05CA03", "classes": ["expectorant"]},
    "clavulanic acid": {"atc": "J01CR02", "classes": ["beta_lactamase_inhibitor"]},
    "ammonium chloride": {"atc": None, "classes": ["expectorant"]},
    "sodium citrate": {"atc": None, "classes": ["expectorant", "electrolyte"]},
    "trisodium citrate": {"atc": None, "classes": ["electrolyte"]},
    "aluminium hydroxide": {"atc": "A02AB01", "classes": ["antacid", "chelation"]},
    "magnesium hydroxide": {"atc": "A02AA04", "classes": ["antacid", "chelation"]},
    "magnesium aluminium silicate": {"atc": None, "classes": ["antacid", "chelation"]},
    "simethicone": {"atc": "A03AX13", "classes": ["antiflatulent"]},
    "sodium carboxymethylcellulose": {"atc": None, "classes": ["antacid_excipient"]},
    "sodium chloride": {"atc": None, "classes": ["electrolyte"]},
    "potassium chloride": {"atc": "A12BA01", "classes": ["electrolyte", "potassium_supplement", "lab_dependent_potassium"]},
    "glucose": {"atc": None, "classes": ["electrolyte_solution_component"]},
    "sodium bicarbonate": {"atc": "A02AH", "classes": ["antacid", "electrolyte"]},
    "citric acid": {"atc": None, "classes": ["antacid_component"]},
    "sodium carbonate": {"atc": None, "classes": ["antacid_component", "electrolyte"]},
    "thiamine": {"atc": "A11DA01", "classes": ["vitamin_supplement"]},
    "riboflavin": {"atc": "A11HA04", "classes": ["vitamin_supplement"]},
    "pyridoxine": {"atc": "A11HA02", "classes": ["vitamin_supplement"]},
    "niacinamide": {"atc": "A11HA01", "classes": ["vitamin_supplement"]},
    "calcium pantothenate": {"atc": None, "classes": ["vitamin_supplement"]},
    "pantothenic acid": {"atc": "A11HA31", "classes": ["vitamin_supplement"]},
    "biotin": {"atc": "A11HA05", "classes": ["vitamin_supplement"]},
    "cyanocobalamin": {"atc": "B03BA01", "classes": ["vitamin_supplement"]},
    "methylcobalamin": {"atc": None, "classes": ["vitamin_supplement"]},
    "l-methylfolate calcium": {"atc": None, "classes": ["vitamin_supplement", "folate"]},
    "pyridoxal-5-phosphate": {"atc": None, "classes": ["vitamin_supplement"]},
    "vitamin a": {"atc": "A11CA01", "classes": ["vitamin_supplement"]},
    "vitamin e": {"atc": "A11HA03", "classes": ["vitamin_supplement"]},
    "zinc": {"atc": "A12CB01", "classes": ["mineral_supplement", "chelation"]},
    "magnesium": {"atc": "A12CC", "classes": ["mineral_supplement", "chelation"]},
    "manganese": {"atc": None, "classes": ["mineral_supplement"]},
    "iodine": {"atc": None, "classes": ["mineral_supplement"]},
    "copper": {"atc": None, "classes": ["mineral_supplement"]},
    "selenium": {"atc": "A12CE02", "classes": ["mineral_supplement"]},
    "chromium": {"atc": None, "classes": ["mineral_supplement"]},
    "grape seed extract": {"atc": None, "classes": ["botanical_extract"]},
    "propyphenazone": {"atc": "N02BB04", "classes": ["analgesic_antipyretic", "pyrazolone"]},
    "menthol": {"atc": None, "classes": ["cough_cold_component"]},
    # Topical-only components (Volini Gel): recognised so the brand
    # resolves, but classes carry no systemic NSAID/salicylate tag -
    # a gel must never be evaluated as an oral equivalent (Lane 2).
    "methyl salicylate": {"atc": None, "classes": ["topical_counterirritant"]},
    "linseed oil": {"atc": None, "classes": ["topical_component"]},
})

# Spelling / salt-form bridges into the canonical names above.
_CANONICAL.update({
    "guaiphenesin": "guaifenesin",
    "clavulanate": "clavulanic acid",
    "potassium clavulanate": "clavulanic acid",
    "nicotinamide": "niacinamide",
    "vitamin c": "ascorbic acid",
    "vitamin d3": "cholecalciferol",
    "vitamin b12": "cyanocobalamin",
    "cobalamin": "cyanocobalamin",
    "dried aluminium hydroxide": "aluminium hydroxide",
    "activated dimethicone": "simethicone",
    "dimethicone": "simethicone",
})

# Generic words users actually type that are NOT a specific salt. They
# resolve to the usual salt but ALWAYS confirm-required: the form/dose
# on the strip decides (e.g. calcium carbonate vs citrate, ferrous
# sulfate vs fumarate, cholecalciferol vs ergocalciferol).
GENERIC_ALIASES: dict[str, dict[str, Any]] = {
    "vitamin d": {"inn": "cholecalciferol",
                  "note": "'Vitamin D' assumed cholecalciferol (D3); ergocalciferol (D2) and dose/IU unverified - confirm strip."},
    "calcium": {"inn": "calcium carbonate",
                "note": "'Calcium' assumed calcium carbonate; salt form (carbonate/citrate) and elemental dose unverified - confirm strip."},
    "ferrous": {"inn": "ferrous sulfate",
                "note": "'Ferrous' assumed ferrous sulfate; salt form (sulfate/fumarate/gluconate) and elemental iron dose unverified - confirm strip."},
    "folate": {"inn": "folic acid",
               "note": "'Folate' assumed folic acid; form (folic acid vs methylfolate) and dose unverified - confirm strip."},
    "insulin": {"inn": "insulin",
                "note": "Insulin type (regular/glargine/aspart/mixed), concentration and dose unverified - confirm vial/pen."},
}


def _key(name: str) -> str:
    """Lookup key: lower, collapse separators, keep alphanumerics."""
    return re.sub(r"[^a-z0-9]+", "", str(name).lower())


AYUSH_KEYS = {_key(a) for a in AYUSH_INPUTS}


def canonical_salt(name: str) -> str:
    n = re.sub(r"\s+", " ", str(name).strip().lower())
    return _CANONICAL.get(n, n)


def usan_name(inn: str) -> str:
    return INN_USAN_BRIDGE.get(canonical_salt(inn), canonical_salt(inn))


def _parse_dose_mg(value: Any) -> float | None:
    """Dose in mg from a number or '250mcg'/'0.25mg'/'1g' string; None if absent."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("dose must be a non-negative number")
    if isinstance(value, (int, float)):
        if value < 0:
            raise ValueError("dose must be non-negative")
        return float(value)
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*(mcg|µg|ug|mg|g)?\s*$",
                 str(value), re.IGNORECASE)
    if not m:
        return None
    factor = {"mcg": 0.001, "µg": 0.001, "ug": 0.001, "mg": 1.0, "g": 1000.0}
    return float(m.group(1)) * factor.get((m.group(2) or "mg").lower(), 1.0)


def _normalise_brand_entry(entry: Any) -> dict[str, Any] | None:
    """Accept Manasa-map schema variants: {salts:[...]} or bare salt list."""
    if isinstance(entry, list):
        entry = {"salts": entry}
    if not isinstance(entry, dict):
        return None
    salts = entry.get("salts") or entry.get("ingredients") or entry.get("components") or []
    out_salts = []
    for s in salts:
        if isinstance(s, str):
            s = {"inn": s}
        if not isinstance(s, dict):
            continue
        inn_raw = s.get("inn") or s.get("generic") or s.get("name") or s.get("salt")
        if not inn_raw:
            continue
        inn = canonical_salt(inn_raw)
        known = KNOWN_SALTS.get(inn, {})
        classes = s.get("classes") or s.get("class") or []
        if isinstance(classes, str):
            classes = [classes]
        route = str(s.get("route") or entry.get("route") or "systemic").lower()
        if route == "topical":
            # Topical route: systemic classes (e.g. diclofenac 'nsaid')
            # must NOT be unioned in - a gel is not an oral NSAID and
            # must not fire triple-whammy/GI-bleed class rules. The
            # engine flags topical salts as could-not-check instead.
            classes = sorted(set(classes) | {"topical"})
        else:
            # Union with known-salt classes so a classless map entry
            # cannot silently disable triad / never-collapse / lab
            # rules (audit P1-8).
            classes = sorted(set(classes) | set(known.get("classes", [])))
        out_salts.append({
            "inn": inn,
            "usan": s.get("usan") or usan_name(inn),
            "atc": s.get("atc") or known.get("atc"),
            "dose_mg": _parse_dose_mg(s.get("dose_mg", s.get("dose"))),
            "dose_iu": s.get("dose_iu"),
            "classes": list(classes),
            "route": route,
            "strength_note": s.get("strength_note") or s.get("note"),
        })
    if not out_salts:
        return None
    return {
        "salts": out_salts,
        "default_frequency_per_day": entry.get("default_frequency_per_day")
        or entry.get("frequency_per_day"),
        "frequency_is_assumption": bool(entry.get("frequency_is_assumption")),
        "note": entry.get("note"),
        # Variant-ambiguous brands (Saridon, Wikoryl, Ascoril...): salts
        # are the common-variant composition, but the strip variant must
        # be confirmed before any dose/safety conclusion.
        "confirm_required": bool(entry.get("confirm_required")),
        "composition_source": entry.get("source") or entry.get("composition_source"),
        "aliases": [str(a) for a in (entry.get("aliases") or [])],
        "route": str(entry.get("route") or "systemic").lower(),
    }


def _load_one_map(path: Path, label: str) -> dict[str, dict[str, Any]]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    brands = raw.get("brands", raw) if isinstance(raw, dict) else raw
    items: list[tuple[str, Any]] = []
    if isinstance(brands, dict):
        items = [(k, v) for k, v in brands.items() if not k.startswith("_")]
    elif isinstance(brands, list):
        for b in brands:
            if isinstance(b, dict) and (b.get("brand") or b.get("name")):
                items.append((b.get("brand") or b.get("name"), b))
    out: dict[str, dict[str, Any]] = {}
    for brand, entry in items:
        norm = _normalise_brand_entry(entry)
        if norm:
            out[_key(brand)] = {"brand": str(brand),
                                "brand_map_source": label, **norm}
    # Aliases point at the same entry; a real brand key always wins over
    # another entry's alias.
    for entry in list(out.values()):
        for alias in entry.get("aliases") or []:
            out.setdefault(_key(alias), entry)
    return out


def load_brand_map(data_dir: Path | None = None) -> tuple[dict[str, dict[str, Any]], str]:
    """Merged brand map: indian_fdc_map.json wins per-brand over the demo
    seed, which fills gaps (audit P1-8). Source labelled per brand."""
    d = Path(data_dir) if data_dir else DATA_DIR
    seed = _load_one_map(d / "demo_fdc_seed.json",
                         "data/demo_fdc_seed.json (fixture, plan demo brands only)")
    indian = _load_one_map(d / "indian_fdc_map.json", "data/indian_fdc_map.json")
    merged = {**seed, **indian}
    if indian and seed:
        label = ("data/indian_fdc_map.json merged over "
                 "data/demo_fdc_seed.json (fixture fills gaps)")
    elif indian:
        label = "data/indian_fdc_map.json"
    elif seed:
        label = "data/demo_fdc_seed.json (fixture, plan demo brands only)"
    else:
        label = "no brand map found"
    return merged, label


_DOSE_RE = re.compile(r"^(.+?)\s+(\d+(?:\.\d+)?)\s*(mcg|µg|ug|mg|g)?$", re.IGNORECASE)

# Combination generic names that decompose to component salts (not brands).
# Cotrimoxazole has no DDInter row under that name; its components do
# (trimethoprim, sulfamethoxazole - verified in loaded vocabulary).
COMBINATION_GENERICS: dict[str, list[str]] = {
    "cotrimoxazole": ["trimethoprim", "sulfamethoxazole"],
    "co-trimoxazole": ["trimethoprim", "sulfamethoxazole"],
    "trimethoprim-sulfamethoxazole": ["trimethoprim", "sulfamethoxazole"],
    "trimethoprim sulfamethoxazole": ["trimethoprim", "sulfamethoxazole"],
    "sulfamethoxazole-trimethoprim": ["trimethoprim", "sulfamethoxazole"],
    "sulfamethoxazole trimethoprim": ["trimethoprim", "sulfamethoxazole"],
}

# Trailing strength as printed on strips: "Telma-H 40", "Atorva 40mg",
# "Ecosprin-AV 75/10", "Acitrom 2". Letters are never stripped, so
# Zerodol-SP can never collapse into Zerodol-P.
_STRENGTH_RE = re.compile(
    r"^(.+?)[\s\-]*(\d+(?:\.\d+)?(?:\s*/\s*\d+(?:\.\d+)?)?)"
    r"\s*(mcg|µg|ug|mg|g)?$", re.IGNORECASE)


def _brand_result(name, hit, freq, dose_override, *, brand_label=None,
                  strength_mg=None, note_extra=None):
    salts = []
    for s in hit["salts"]:
        salt = dict(s)
        if dose_override is not None and len(hit["salts"]) == 1:
            salt["dose_mg"] = dose_override
        elif strength_mg is not None and len(hit["salts"]) == 1:
            salt["dose_mg"] = strength_mg
        salt["source_brand"] = brand_label or hit["brand"]
        salts.append(salt)
    note = hit.get("note")
    if note_extra:
        note = f"{note} {note_extra}".strip() if note else note_extra
    return {
        "input": name, "brand": brand_label or hit["brand"],
        "mapping_status": "MAPPED", "salts": salts,
        "frequency_per_day": freq if freq is not None else (
            hit.get("default_frequency_per_day") or 1),
        "brand_map_source": hit.get("brand_map_source"),
        "frequency_is_assumption": bool(
            freq is None and hit.get("frequency_is_assumption")),
        "note": note,
        "confirm_required": bool(hit.get("confirm_required")),
        "composition_source": hit.get("composition_source"),
        "route": hit.get("route") or "systemic",
    }


_FORM_WORDS = {
    "tablet", "tablets", "capsule", "capsules", "syrup", "suspension",
    "injection", "cream", "gel", "drops", "inhaler", "tab", "cap",
    "sr", "er", "pr", "xl", "dt", "strip", "bottle",
}


def _strip_form_words(name: str) -> str:
    """'Benadryl Syrup' / 'Dolo 650 Tablet' -> base name. Only trailing
    dosage-form words; variant letters (SP, GP, LC, H) are never stripped."""
    parts = re.split(r"[\s\-]+", name.strip())
    while len(parts) > 1 and parts[-1].lower().strip(".") in _FORM_WORDS:
        parts.pop()
    return " ".join(parts)


def _salt_dict(inn: str, dose_mg: float | None, source_brand: Any) -> dict[str, Any]:
    known = KNOWN_SALTS.get(inn, {})
    return {
        "inn": inn, "usan": usan_name(inn), "atc": known.get("atc"),
        "dose_mg": dose_mg, "dose_iu": None,
        "classes": list(known.get("classes", [])),
        "source_brand": source_brand,
    }


def resolve_input(item: Any, brand_map: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Resolve one baseline/addition item (str or dict) to salts.

    Dict form: {name|brand|drug, frequency_per_day|doses_per_day, dose_mg}.
    Returns mapping_status MAPPED | MAPPED_SALT | AYUSH_NOT_ASSESSED |
    UNMAPPED. Brand+strength strip text ("Telma-H 40", "Atorva 40") is
    parsed by stripping only a trailing numeric strength and retrying;
    letter suffixes are never stripped (Zerodol-SP != Zerodol-P).
    """
    if isinstance(item, dict):
        name = str(item.get("name") or item.get("brand") or item.get("drug") or "").strip()
        freq = item.get("frequency_per_day", item.get("doses_per_day"))
        dose_override = item.get("dose_mg")
    else:
        name, freq, dose_override = str(item).strip(), None, None
    if freq is not None:
        if isinstance(freq, bool) or not isinstance(freq, (int, float)) \
                or not math.isfinite(freq) or freq <= 0:
            raise ValueError(
                f"frequency_per_day for '{name}' must be a positive number, got {freq!r}")
        freq = float(freq)
    if dose_override is not None:
        dose_override = _parse_dose_mg(dose_override)

    lowered = re.sub(r"\s+", " ", name.strip().lower())
    if lowered in AYUSH_INPUTS or _key(name) in AYUSH_KEYS:
        return {
            "input": name, "brand": None,
            "mapping_status": "AYUSH_NOT_ASSESSED", "salts": [],
            "frequency_per_day": freq if freq is not None else 1,
            "frequency_is_assumption": False,
            "note": ("AYUSH/herbal input recognised but NOT assessed: no "
                     "curated AYUSH interaction map with provenance is "
                     "loaded, and no AYUSH checking is claimed."),
            "brand_map_source": None,
        }

    components = COMBINATION_GENERICS.get(lowered)
    if components:
        salts = []
        for inn in components:
            known = KNOWN_SALTS[inn]
            salts.append({
                "inn": inn, "usan": usan_name(inn), "atc": known.get("atc"),
                "dose_mg": None, "dose_iu": None,
                "classes": list(known.get("classes", [])),
                "source_brand": name,
            })
        return {
            "input": name, "brand": name, "mapping_status": "MAPPED",
            "salts": salts,
            "frequency_per_day": freq if freq is not None else 1,
            "frequency_is_assumption": False,
            "note": ("Combination generic decomposed to component salts; "
                     "strength per component unverified - verify strip."),
            "brand_map_source": "combination generic (component salts)",
            "confirm_required": True, "composition_source": None,
        }

    hit = brand_map.get(_key(name))
    if hit:
        return _brand_result(name, hit, freq, dose_override)

    # Dosage-form words: "Benadryl Syrup", "Dolo 650 Tablet".
    stripped = _strip_form_words(name)
    if stripped and _key(stripped) != _key(name):
        retry = resolve_input(
            {"name": stripped, "frequency_per_day": freq,
             "dose_mg": dose_override}, brand_map)
        if retry["mapping_status"] != "UNMAPPED":
            retry["input"] = name
            return retry

    # FDC written as salts: "amoxicillin + clavulanic acid",
    # "telmisartan/hydrochlorothiazide", "paracetamol 500 + caffeine 50".
    # Every component must be a known salt/alias - a partial split is
    # never silently accepted.
    if "+" in name or "/" in name:
        parts = [p.strip() for p in re.split(r"[+/]", name) if p.strip()]
        if len(parts) >= 2:
            salts, ok = [], True
            for part in parts:
                pm = _DOSE_RE.match(part)
                base_part = pm.group(1) if pm else part
                dose = (_parse_dose_mg(f"{pm.group(2)}{pm.group(3) or 'mg'}")
                        if pm else None)
                alias = GENERIC_ALIASES.get(
                    re.sub(r"\s+", " ", base_part.strip().lower()))
                inn_part = alias["inn"] if alias else canonical_salt(base_part)
                if inn_part not in KNOWN_SALTS:
                    ok = False
                    break
                salts.append(_salt_dict(inn_part, dose, name))
            if ok:
                return {
                    "input": name, "brand": name, "mapping_status": "MAPPED",
                    "salts": salts,
                    "frequency_per_day": freq if freq is not None else 1,
                    "frequency_is_assumption": False,
                    "note": ("Combination split into component salts; "
                             "per-component strength unverified unless "
                             "printed - verify strip."),
                    "brand_map_source": "combination generic split (component salts)",
                    "confirm_required": False, "composition_source": None,
                }

    # Generic word -> usual salt, always confirm-required (see
    # GENERIC_ALIASES). Insulin is also a known salt; the alias path
    # wins so the type-unverified warning is never lost.
    alias = GENERIC_ALIASES.get(lowered)
    if alias:
        return {
            "input": name, "brand": None, "mapping_status": "MAPPED_SALT",
            "salts": [_salt_dict(alias["inn"], dose_override, None)],
            "frequency_per_day": freq if freq is not None else 1,
            "frequency_is_assumption": False, "note": alias["note"],
            "brand_map_source": None,
            "confirm_required": True, "composition_source": None,
        }

    # Brand + trailing strength: strip ONLY the numeric strength, retry.
    sm = _STRENGTH_RE.match(name)
    if sm:
        base, strength_raw, unit = sm.group(1).strip(), sm.group(2), sm.group(3)
        single_strength = None
        if "/" not in strength_raw:
            single_strength = _parse_dose_mg(
                f"{strength_raw}{unit or 'mg'}")
        base_hit = brand_map.get(_key(base))
        if base_hit:
            # Multi-salt FDC: seed composition kept; a differing printed
            # strength is flagged, never silently applied to one salt.
            note_extra = None
            if len(base_hit["salts"]) > 1:
                note_extra = (f"Printed strength '{strength_raw}' parsed; "
                              "FDC composition from brand map - verify "
                              "strip strength matches.")
            return _brand_result(
                name, base_hit, freq, dose_override,
                brand_label=name, strength_mg=single_strength,
                note_extra=note_extra)
        # Base-brand index: "Atorva 40" -> seed "Atorva 20" entry, dose
        # replaced by printed strength. Single-salt brands only, so an
        # FDC strength can never be misapplied (Glycomet-GP 2 stays
        # UNMAPPED until an explicit entry exists).
        base_key = _key(base)
        for key, entry in brand_map.items():
            if re.sub(r"\d+$", "", key) == base_key \
                    and len(entry["salts"]) == 1:
                return _brand_result(
                    name, entry, freq, dose_override, brand_label=name,
                    strength_mg=single_strength,
                    note_extra=(f"Resolved by strength-strip from "
                                f"'{entry['brand']}' brand entry; dose "
                                "from printed strength."))
    else:
        # Bare base brand ("Atorva", "Ecosprin"): single-salt only,
        # dose unknown rather than assumed from another strength.
        base_key = _key(name)
        for key, entry in brand_map.items():
            if re.sub(r"\d+$", "", key) == base_key \
                    and len(entry["salts"]) == 1:
                result = _brand_result(
                    name, entry, freq, dose_override, brand_label=name,
                    note_extra="Strength not stated - dose unverified.")
                if dose_override is None:
                    result["salts"][0]["dose_mg"] = None
                return result

    # Bare salt, optionally with trailing dose ("metformin 500", "digoxin").
    candidate, parsed_dose = name, None
    m = _DOSE_RE.match(name)
    if m and canonical_salt(m.group(1)) in KNOWN_SALTS:
        candidate = m.group(1)
        parsed_dose = _parse_dose_mg(f"{m.group(2)}{m.group(3) or 'mg'}")
    inn = canonical_salt(candidate)
    if inn in KNOWN_SALTS:
        known = KNOWN_SALTS[inn]
        return {
            "input": name, "brand": None, "mapping_status": "MAPPED_SALT",
            "salts": [{
                "inn": inn, "usan": usan_name(inn), "atc": known.get("atc"),
                "dose_mg": dose_override if dose_override is not None else parsed_dose,
                "dose_iu": None, "classes": list(known.get("classes", [])),
                "source_brand": None,
            }],
            "frequency_per_day": freq if freq is not None else 1,
            "frequency_is_assumption": False, "note": None,
            "brand_map_source": None,
            "confirm_required": False, "composition_source": None,
        }

    # UNMAPPED, but never a dead end: fuzzy suggestions for the user to
    # confirm. A suggestion is NEVER auto-resolved into a salt.
    suggestions: list[dict[str, Any]] = []
    try:
        from src.normalization.search import search_drugs
        suggestions = [
            {"name": s["name"], "match_type": s["match_type"],
             "salts": s["salts"], "confirm_required": True}
            for s in search_drugs(name, brand_map=brand_map, limit=5)
            if s["match_type"] in ("fuzzy", "prefix", "substring")
        ]
    except Exception:
        suggestions = []
    return {
        "input": name, "brand": None, "mapping_status": "UNMAPPED", "salts": [],
        "frequency_per_day": freq if freq is not None else 1,
        "frequency_is_assumption": False,
        "note": ("Could not be resolved offline. Suggestions below are "
                 "fuzzy matches only - confirm the exact strip before "
                 "any evaluation." if suggestions else
                 "Could not be resolved offline; no close match found."),
        "brand_map_source": None,
        "confirm_required": True, "composition_source": None,
        "suggestions": suggestions,
    }
