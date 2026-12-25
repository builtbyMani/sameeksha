# Voice grammar (deterministic, no LLM)

Source of truth: `VOICE_GRAMMAR` in `src/voice/intents.py`. Every
example below is locked by `tests/test_voice_grammar.py` to classify
to its intent and to answer in en-IN and te-IN. The mic is not limited
to the 3 displayed chips: chips are examples, this grammar is the
recognised surface.

**34 question forms**, 125 locked examples, 27 answer intents + guard bucket.

## Answer contract (all families)

- Guards run first and override everything: emergency (incl. overdose),
  pregnancy/breastfeeding, child, stop/change/double-dose, symptom/
  diagnosis. Guard wording exists in English, Telugu script, Telugu
  transliteration, and Hindi transliteration where already present.
- Clinical content is rendered only from recorded regimen fields or
  server-recomputed evaluation cards (`api_voice` recomputes; client
  `last_evaluation`, schedule fields, tier/topical flags are never
  trusted). Mechanism wording is quoted from card fields.
- Unknown drug / unassessed pair / missing recorded detail is answered
  as UNASSESSED or not-recorded, never as safe.
- No patient-directive stop/change/double advice. Missed-dose, food and
  alcohol answers are general, non-directive, and route to the
  doctor/pharmacist. Lab-meaning answers are general information plus
  any flagged lab card; the user's own value is not interpreted.
- Slots (`slots` in the response): `mentions` (known/regimen brands or
  salts only), `lab_topic`, `schedule_focus`, `timing_slot`.
- Bare family names spoken for an interaction (Zerodol, Telma,
  Ecosprin, Glycomet, Dolo) require on-screen exact-strip confirmation;
  an exact named variant (Zerodol-P) is evaluated server-side.
- Reminders/next-dose are honest about state: the backend cannot set a
  phone reminder and does not know which doses were taken.

## Forms

| Form | Intent | Slots | Examples (en / Telugu script / transliteration) |
|---|---|---|---|
| list_meds | LIST_CURRENT_MEDS | - | What are my current medicines?<br>Read out my medicines<br>నా ప్రస్తుత మందులు ఏమిటి?<br>na mandulu emiti?<br>mandulu perlu cheppu |
| count_meds | COUNT_MEDS | - | How many medicines am I taking?<br>ఎన్ని మందులు ఉన్నాయి?<br>enni mandulu unnayi? |
| schedule_all | REGIMEN_SCHEDULE | schedule_focus | When and how long should I take them?<br>ఎప్పుడు ఎన్ని రోజులు వాడాలి?<br>enni rojulu vesukovali, eppudu? |
| schedule_named | REGIMEN_SCHEDULE | mentions, schedule_focus | When should I take Atorva 20?<br>How many times a day is Telma-H?<br>tablet eppudu vesukovali, Telma-H? |
| schedule_duration | REGIMEN_SCHEDULE | mentions, schedule_focus | How many days course is Ecosprin 75?<br>enni rojulu course, Ecosprin 75? |
| schedule_food_timing | REGIMEN_SCHEDULE | mentions, schedule_focus | Before food or after food, Glycomet-GP 1?<br>annam mundu a tarvata a, Glycomet-GP 1? |
| schedule_slot_filter | REGIMEN_SCHEDULE | timing_slot | Which medicines in the morning?<br>What are my night medicines?<br>ఉదయం మందులు ఏమిటి?<br>ratri mandulu emiti? |
| scanned_safety | CHECK_SCANNED_SAFETY | mentions | Is this scanned medicine safe for me?<br>Is this strip okay for me?<br>ఈ మందు వాడవచ్చా, ప్రమాదమా?<br>ee mandu pramadam a, vadavacha?<br>bro ee strip safe a? |
| interaction_named_pair | INTERACTION_BETWEEN | mentions | Does Zerodol-P interact with Telma-H?<br>Can I take Zerodol-P and Ecosprin 75 together?<br>Is Zerodol-P safe with Telma-H?<br>Zerodol-P Telma-H kalipi vesukovacha? |
| interaction_named_vs_regimen | INTERACTION_BETWEEN | mentions | Does Zerodol-P interact with my medicines? |
| why_flagged | WHY_FLAGGED | mentions | Why was this flagged?<br>Explain the warning<br>ఎందుకు హెచ్చరిక వచ్చింది?<br>enduku warning vachindi? |
| what_changed | WHAT_CHANGED | - | What changed after adding this?<br>Is there a new warning?<br>ఏమి మారింది?<br>emi maarindi?<br>kotha warning unda? |
| warnings_summary | WARNINGS_SUMMARY | - | How many warnings are there?<br>Are there any warnings?<br>ఎన్ని హెచ్చరికలు ఉన్నాయి?<br>enni warnings unnayi?<br>warnings enni unnayi? |
| lab_status | LAB_DRIFT_STATUS | lab_topic | What does my kidney lab report say?<br>కిడ్నీ రిపోర్ట్ ఎలా ఉంది?<br>kidney report ela undi? |
| lab_meaning_egfr | LAB_MEANING | lab_topic | What does eGFR mean?<br>eGFR ante enti?<br>eGFR అంటే ఏమిటి? |
| lab_meaning_potassium | LAB_MEANING | lab_topic | What does potassium mean?<br>My potassium is high, what does it mean?<br>potassium ante enti?<br>పొటాషియం అంటే ఏమిటి? |
| lab_meaning_creatinine | LAB_MEANING | lab_topic | What does creatinine mean?<br>creatinine ante enti? |
| ask_doctor | ASK_DOCTOR | - | What should I ask my doctor?<br>Questions for my doctor<br>డాక్టర్‌ను ఏమి అడగాలి?<br>doctor ni emi adagali?<br>doctor em adagali? |
| discharge_summary | DISCHARGE_SUMMARY | - | Read my discharge summary<br>Summarise my discharge<br>డిశ్చార్జ్ సారాంశం చదవండి<br>discharge summary cheppu |
| reminders | REMINDERS | mentions | Remind me to take my medicines<br>Set a reminder for my tablets<br>రిమైండర్ పెట్టండి<br>reminder pettandi<br>gurthu cheyyi |
| missed_dose | MISSED_DOSE | mentions | I missed my dose, what should I do?<br>I forgot to take my tablet<br>మాత్ర మర్చిపోయా<br>tablet marchipoya<br>dose miss ayindi<br>dose marchipoya |
| food_caution | FOOD_CAUTION | mentions | Can I eat banana with Telma-H?<br>Is there a food interaction?<br>ఏమి తినవచ్చా?<br>emi tinavacha? |
| alcohol_caution | ALCOHOL_CAUTION | mentions | Can I drink alcohol with these medicines?<br>మద్యం తాగవచ్చా?<br>madhyam taagavacha? |
| topical_question | TOPICAL_QUESTION | mentions | Is Volini Gel safe to apply?<br>Can I apply this gel?<br>జెల్ రాసుకోవచ్చా?<br>gel raasukovacha? |
| unknown_drug | UNKNOWN_DRUG | - | What is this medicine?<br>This is an unknown medicine, is it safe?<br>తెలియని మందు ప్రమాదమా?<br>teliyani mandu pramadam a?<br>ee mandu peru teliyadu |
| med_salt | MED_SALT | mentions | What salts are in Telma-H?<br>What is in Glycomet-GP 1?<br>Telma-H lo emi salts unnayi? |
| med_purpose | MED_PURPOSE | mentions | What is Telma-H for?<br>Why am I taking Atorva 20?<br>దేనికి ఈ మందు?<br>deniki ee mandu? |
| duplicate_check | DUPLICATE_CHECK | - | Am I taking the same salt twice?<br>Is there a duplicate medicine?<br>oke salt rendu mandullo unda? |
| follow_up | FOLLOW_UP | mentions | When is my follow up?<br>When is the next review?<br>ఫాలో-అప్ ఎప్పుడు?<br>follow up eppudu? |
| side_effects | SIDE_EFFECTS_INFO | mentions | What are the side effects of Telma-H?<br>దుష్ప్రభావాలు ఏమిటి?<br>dushprabhavalu emiti? |
| allergy | ALLERGY_INFO | mentions | I have an allergy, can I take this?<br>అలర్జీ ఉంది, ఈ మందు వాడవచ్చా?<br>allergy undi, ee mandu vadavacha? |
| refill_supply | REFILL_SUPPLY | - | How many tablets are left?<br>When should I refill?<br>ఎన్ని మాత్రలు మిగిలాయి?<br>enni tablets unnayi? |
| next_dose | NEXT_DOSE | - | When is my next dose?<br>తదుపరి మోతాదు ఎప్పుడు?<br>tarvata dose eppudu? |
| help | HELP | - | What can you do?<br>Help<br>ఏమి అడగవచ్చు?<br>emi adagavachu? |

## Known gaps

- Mention matching covers demo/known brands + salts and regimen brands;
  an unknown spoken brand name cannot be slot-filled, so unknown-drug
  forms rely on explicit unknown/this-medicine wording or the scan state.
- Purpose/indication, side-effect lists, allergy, refill/supply and
  food/alcohol interaction data are not in the recorded regimen, so
  those families answer not-recorded/not-assessed by design.
- Telugu answers use locked templates; card titles/mechanisms quoted
  from evaluation remain in their source language.
