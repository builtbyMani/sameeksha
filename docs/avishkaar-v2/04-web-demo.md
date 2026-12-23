# Agent D Audit — Web Demo UX / Infra (READ-ONLY)

Scope: `~/workspace/ladip-audit/web` (Next 14.2.21, React 18.3.1, Tailwind 3.4) vs Master Plan v2.0 hero demo. No files edited, no build run (would write `.next/`), no installs.

## Verdict in one line

Do **not** surgically patch the 3,952-line `LadipWorkspace.tsx` into the Ramesh workbench. The minimal-risk move is: **new small workbench component + pure deterministic demo engine, swapped in at `src/app/page.tsx`, old workspace kept untouched behind it until the new route passes acceptance, then deleted.** Everything else (Tailwind, palette, chip/card patterns, SVG chart idiom, image compression) is reused. Patching the monolith means fighting 4 workflows, auth, hero, EHR/OCR and FAERS explorer state that the demo must not show — deletion-by-bypass is smaller than deletion-by-editing.

---

## 1. Current state (evidence)

### 1.1 Routing & "login wall"
- Only one route: `src/app/page.tsx` (6 lines) renders `<LadipWorkspace/>`. No `/demo`. Workflows are query params (`?workflow=discovery|safety|ehr|faers`, `?patient=PT_…`) parsed in `LadipWorkspace.tsx:369-407`; unknown values render an in-page 404 block (`:2000`), plus `src/app/not-found.tsx`.
- **There is no hard login wall** — `/` renders fully logged-out. But there is a *perceived* one: "Patient Sign In" button in header (`:867-875`), Supabase/biometric modal (`:1253-1429`), dose-reminder notification (`:1204`, `lib/supabase.ts:202-241`). On stage this invites the exact "login wall" criticism and a judge asking to see auth work. `lib/supabase.ts` is misnamed — it never imports `@supabase/supabase-js` (that dependency in `package.json:14` is dead weight); it POSTs to FastAPI `/api/v1/auth/login` and stores a token in `localStorage` (`ladip_supabase_secure_session_v1`), which `lib/api.ts:15-28` attaches as Bearer to every call.
- The real demo killer is not login, it's the **hero**: `LadipWorkspace.tsx:1507` is `min-h-[calc(100svh-112px)]` of jargon marketing ("Personalised pharmacovigilance to restore clinical strength", unverified `20.7M+ FAERS / 203x PRR / 10-Pt Naranjo` stats at `:1565-1592`) before the workspace at `:1959`. A judge scanning the QR sees a landing page, not Ramesh. Plan requires workbench above the fold, zero scroll.

### 1.2 API / fallback behaviour — the dangerous part
- `lib/api.ts` (1,255 lines): `NEXT_PUBLIC_API_URL` empty ⇒ relative `/api/v1/*`, proxied by rewrites in `next.config.mjs` to `BACKEND_URL` (default `http://127.0.0.1:8000`). **Zero timeouts, zero `AbortController` anywhere** (7 `fetch(` in api.ts, 1 in supabase.ts). A sleeping/404/hanging backend hangs every spinner indefinitely.
- On mount the workspace fires health + patients + profile + alerts + safety-check + FAERS-simulate (`:409-528`) — including for workflows not on screen. Wasteful and 4–6 chances to hang.
- Fallback exists but is **clinically dishonest** and must not survive into the demo:
  - `runSafetyCheck` offline (`api.ts:791-832`): any drug not in a 6-item substring list (`ibuprofen, naproxen, amiodarone, bactrim, trimethoprim, omeprazole`) returns **`LOW_RISK_COMPATIBLE` + "COMPATIBLE: …shows no interaction signals"** — silent-safe for unknown drugs, the exact failure the plan bans. Critical path invents `prr: 14.8, chi2: 2840.5, cases: 1420`.
  - `simulateDrugCombo` offline (`:834-937`): hardcoded PRR/χ²/case counts per substring; unknown combo ⇒ `signals_count: 0, status: "success"` (silent zero); `includeLiveFda` returns **fabricated** "live FDA" reaction counts (`:927-935`).
  - `FALLBACK_PROFILES/FALLBACK_ALERTS` (`:40-661`): hand-typed patients/alerts with invented statistics; default patient is the *old* Ramesh Sharma (Warfarin+Aspirin+Ibuprofen, already bleeding) — wrong hero case.
  - `extractPatientTimeline` offline (`:1075-1255`): any non-text file with no text silently becomes a fabricated "Vikram Deshmukh" profile. If OCR is demoed, this is a landmine.
- Good bones to reuse: fallback-seeded initial state (`LadipWorkspace.tsx:272-277`) so first paint never waits on network; `compressImageFile` (`api.ts:939-990`) for strip-photo upload; brand→salt map concept in `resolveWebMedicine` (`LadipWorkspace.tsx:157-237`, already knows Combiflam/Dolo/Ecosprin — but not Zerodol-P/Telma-H/Glycomet-GP/Meftal-Spas, and substring matching misfires, e.g. `pan` matches inside other words).

### 1.3 Banned-content occurrences (must be zero on demo route)
| Term | Where |
|---|---|
| `LOW_RISK_COMPATIBLE` | `lib/types.ts:129`, `lib/api.ts:801`, `LadipWorkspace.tsx:2759,2770` (+ "COMPATIBLE:" text `api.ts:829`) |
| DTAS / temporal_score | `BklitCharts.tsx:218-255` ("Temporal DTAS" ring), `LadipWorkspace.tsx:767,2197,2393`, `types.ts` `temporal_score` |
| Auto-Naranjo | `api.ts` `buildFallbackNaranjo` + questions `:355-369`, hero "10-Pt Naranjo", `layout.tsx:7` meta, footer link |
| Suppression framing | 63 hits in LadipWorkspace, 54 in api.ts (incl. `suppression_reason`, "LONGITUDINAL ALERT SUPPRESSION" `:2539`, ">180d Tolerance Suppression" `:3539`) |
| Directive text | `api.ts:449` "IMMEDIATE ACTION: Discontinue Ibuprofen… Hold Warfarin… initiate IV PPI", `:507` "Hold Simvastatin… Administer IV…", `:564` "EMERGENCY ACTION: Stop… Initiate IV Leucovorin", `:828` "CONTRAINDICATED:…", `:1057` "Discontinue or adjust…", `supabase.ts:214` "Time to take your scheduled regimen" (patient directive) |
| Disclaimer / UNASSESSED | **Absent.** No disclaimer, no `UNASSESSED`/`NOT_ASSESSED`, no override log anywhere in `src/`. |

Note: plan's own action-card wording ("Hold oral NSAID…") is clinician-facing decision support — keep that register, add "for clinician review" framing + disclaimer; delete patient-directed and emergency-directive text above.

### 1.4 Mobile / responsiveness
Generally competent Tailwind (sm/md/lg grids, `overflow-x-auto` tables, mobile menu `:1431`). Risks: patient dropdown `w-[340px]` (`:1051`) overflows a 320px phone; hero `text-5xl` + `grid-cols-3` stats cramped at 360px; chart tooltips hover-first (`BklitCharts.tsx` timeline/ring); `text-[10px]/[11px]` labels illegible on projector. None of this matters if the workbench is new — spec it mobile-first (§3) and test 360/390/768/1280 + projector.

### 1.5 Build / deploy risks
- No `node_modules`, no ESLint config (`next lint` will prompt interactively — don't gate on it), no tests. `tsconfig` strict — unused imports after deletions will fail `next build` type-check; that's the most likely build break.
- Entire app is one client component + framer-motion + phosphor-icons: heavy first load on campus 4G. New workbench should import neither framer-motion nor HormnIllustrations (741 lines) — plain CSS transitions, inline SVG.
- `globals.css:1` `@import` Google Fonts — **fails/blocks offline** and on flaky Wi-Fi; swap to system font stack (keep CSS vars) for demo build.
- `next.config.mjs` rewrites are incompatible with static export (`output: 'export'`), and `BACKEND_URL` is read at server start — on Vercel the rewrite target must be set correctly at deploy; a wrong value silently proxies to `127.0.0.1:8000` = dead. Prefer client-side timeout+failover (§2.3) so correctness doesn't depend on rewrite config.
- No service worker/manifest — "offline" means page-already-loaded or localhost `next start`, not installable PWA. Don't build a PWA overnight.

---

## 2. Target architecture (exact files)

### 2.1 New files (small, single-purpose)
| File | Contents | Budget |
|---|---|---|
| `src/lib/demo-types.ts` | `Regimen`, `Salt`, `DeltaAlert {severity, title, mechanism, action, provenance[]}`, `Assessment = assessed \| UNASSESSED`, `DemoState {strips added, eGFR, inr?}` | ~80 lines |
| `src/lib/demo-engine.ts` | **Pure, deterministic, no fetch.** FDC decomposition (from generated `indian_fdc_map.json` subset), baseline pair list, delta rules (Triple Whammy, GI bleed, paracetamol duplication, eGFR<30 metformin/HCTZ), sandbox pair lookup over bundled verified pairs, unknown ⇒ `UNASSESSED`. Same module imported by client and API route. | ~350 lines |
| `src/lib/demo-data.json` | **Generated, not hand-typed**: Ramesh baseline, strip chips, baseline pairs with DDInter severity/provenance, sandbox pairs (incl. Digoxin+Amiodarone). Generated by backend script from `ddinter.db`; commit generator + output. If a number isn't in this file with provenance, UI doesn't show it. | generated |
| `src/lib/demo-client.ts` | `fetchWithTimeout(2000)` + response-shape validation + provenance check; on timeout/non-200/bad shape ⇒ run `demo-engine` locally, return `{result, source: 'backend' \| 'local'}`. | ~70 lines |
| `src/app/api/demo/route.ts` | POST handler: proxy to FastAPI with 2s `AbortController`; on any failure run `demo-engine` server-side. (Plan's "Next.js API route failover".) | ~50 lines |
| `src/components/RameshWorkbench.tsx` | The whole demo screen (§3). No framer-motion, no auth import. | ~600 lines |
| `src/components/RiskCurve.tsx` | Inline-SVG step curve (§3.4), pattern borrowed from `BklitCharts` but new. | ~120 lines |
| `src/lib/nabh-pdf.ts` | `exportNabhPdf(state, result)` — dynamic `import('jspdf')` so it never blocks first paint; disclaimer + sign-off line + audit log of collapsed pairs. | ~150 lines |
| `src/components/JuryChangelog.tsx` | Static list from `src/lib/jury-changelog.json` (empty-state copy pre-written; edit JSON on campus, no code change). | ~60 lines |

### 2.2 Edited files (surgical)
- `src/app/page.tsx` — render `<RameshWorkbench/>`. (Optionally keep old UI at `src/app/legacy/page.tsx` importing `LadipWorkspace` for one checkpoint, then delete both.)
- `src/app/layout.tsx` — title/description to Register-A language; drop Naranjo/suppression meta.
- `src/app/globals.css` — remove Google Fonts `@import`; system stack; add `@media print` rules as PDF fallback.
- `package.json` — add `jspdf` only (dynamic import); remove `@supabase/supabase-js` when legacy deleted. Nothing else.

### 2.3 Failover chain (2s, three layers, honest badge)
1. UI calls `demo-client` → `POST /api/demo` (2s timeout).
2. Route proxies FastAPI (2s timeout) → validated response ⇒ `source:'backend'`.
3. Route failure ⇒ route runs `demo-engine` ⇒ `source:'local-server'`. Route itself unreachable (offline after load, localhost static) ⇒ client runs `demo-engine` directly ⇒ `source:'local-client'`.
UI shows a small, honest source badge ("Live engine" / "Local deterministic engine — backend unreachable"). Never silently pretend local = live. Sandbox honesty limit: offline, only bundled verified pairs are assessable; everything else returns `UNASSESSED` — safe direction, say so in Q&A.

### 2.4 Reuse / delete
- **Reuse**: Tailwind config + palette, card/chip/button class patterns, `SAFETY_PRESETS` chip pattern (`LadipWorkspace.tsx:148-155`), `compressImageFile` if strip-photo upload is kept, Bklit SVG idiom (not the component).
- **Delete after acceptance** (not before): `LadipWorkspace.tsx`, `HormnIllustrations.tsx`, `BklitCharts.tsx`, `lib/api.ts`, `lib/supabase.ts`, `lib/types.ts` (superseded by demo-types), `@supabase/supabase-js` dep. Until then they're unreachable from `/` — verify with grep that demo route imports none of them, so banned strings (§1.3) can't render even if still in repo. Final grep gate before submission: `LOW_RISK_COMPATIBLE|DTAS|Naranjo|IMMEDIATE ACTION|Time to take` = 0 hits in `src/`.

---

## 3. Workbench spec (single screen, zero login, above the fold)

Layout: header strip (LADIP + source badge + disclaimer link) → comparison strip → two columns desktop / one column mobile: left = regimen + strip chips + sliders; right = risk curve + action cards. Tabs below fold: Sandbox | Jury Changelog. No hero, no patient switcher, no auth button.

1. **7-vs-0 strip — gated on verification.** Render counts **from engine output, never hardcoded**: `Static pairwise check: {N} baseline alerts` vs `LADIP delta: 0 new alerts — {N} baseline pairs collapsed, audit-logged`. Only ship "7" if backend/clinical audit confirms exactly 7 real DDInter low/moderate pairs among the 6 baseline salts; if verified N≠7, show N and fix deck/script to match. Collapsed pairs must be expandable (tap to list each pair + severity + provenance) — "0" without an audit trail reads as suppression. Never label baseline "safe/compatible".
2. **Regimen card**: Ramesh Rao, 68M, Ward 4B discharge; 4 brands each showing unpacked salts (Telma-H→Telmisartan+HCTZ, Glycomet-GP 1→Metformin+Glimepiride, Atorva 20, Ecosprin 75); eGFR 62, BP 128/80. "6 salts = 15 pairs" caption.
3. **Strip chips**: Zerodol-P, Combiflam, Dolo-650, Meftal-Spas — large tap targets (≥44px), each shows unpacked salts on tap, toggle on/off, reset button. Optional camera/file upload beside chips (reuse `compressImageFile`) with chips as the guaranteed path — never let OCR be the only path. Adding Zerodol-P/Combiflam fires exactly the 2 red action cards (Triple Whammy AKI; GI bleed ± cardioprotection-block for Combiflam); Dolo-650 after Zerodol-P fires paracetamol-duplication card. Action cards: title/severity, mechanism one-liner, clinician action, provenance chips (DDInter 2.0 / mechanistic triad rule / openFDA class-level — only what's actually verified; no invented Ω/PRR numbers).
4. **Sliders + risk curve**: eGFR slider 62→26 (range ~15–90) is the mic-drop: crossing <30 flips Metformin card red + HCTZ warning, zero new drugs. **INR slider warning**: Ramesh's baseline has no anticoagulant, so an INR slider on his screen is clinically meaningless and a doctor-judge will spot it. Either omit INR from Ramesh screen (keep in sandbox/Acitrom scenario) or render it disabled with "not applicable — no anticoagulant in regimen". Do not fake an INR effect. Risk curve: deterministic **step** function of engine state (ordinal tier or delta-alert count vs demo timeline: baseline → +strip → eGFR drop), annotated event markers; no invented continuous probability/percentage axis.
5. **Sandbox tab**: two drug inputs with fuzzy autocomplete from FDC map; result = DDInter severity+provenance, or full-width amber `UNASSESSED — NOT IN DATABASE (CLINICAL JUDGMENT REQUIRED)`. Unknown must never render green/empty. Preload hint: "Try Digoxin + Amiodarone — or invent a name."
6. **Jury Changelog tab**: empty state ("Round 1 feedback will be shipped and logged here with commit hashes") + JSON-driven entries.
7. **NABH PDF**: one click → jsPDF file with regimen, salts, collapsed-pair audit log, active action cards, lab values, disclaimer, clinician sign-off line, timestamp, source badge. Print-stylesheet fallback if jsPDF fails.
8. **Disclaimer** visible on screen footer + PDF: clinician/pharmacist decision support, not a substitute for clinical judgment, demo patient.

## 4. Offline / localhost mode
- Prebuild on MacBook (`next build` then `next start`), test with Wi-Fi off **after** page load and via fresh localhost load; fonts local/system; no external requests in demo path (grep for `https://` in new files = 0 except maybe none).
- Carry: prebuilt localhost + 60s offline video + printed PDFs (per plan). QR points to Vercel; localhost is presenter fallback, not judge path.

## 5. Build sequence with audit checkpoints
1. `demo-types` + `demo-data.json` generation contract agreed with backend agent → **audit: every number has provenance; baseline N verified or strip copy adjusted.**
2. `demo-engine` + unit checks (baseline, +Zerodol, +Combiflam, +Dolo, eGFR 26, unknown drug, Digoxin+Amiodarone) → **audit: unknown ⇒ UNASSESSED, no green-safe path exists in code.**
3. `demo-client` + `/api/demo` route → **audit: kill backend, delay backend >2s, return garbage JSON — all three fall over to local with badge, <2.5s perceived.**
4. `RameshWorkbench` + `RiskCurve` + swap `page.tsx` → **audit: 60s script timed on phone 390px + laptop; zero scroll to first interaction.**
5. PDF + sandbox + changelog → **audit: PDF opens, disclaimer present, fake drug UNASSESSED.**
6. Delete legacy files/deps, grep gates (§2.4), `next build` clean, airplane-mode localhost test → **final re-audit.**

## 6. Acceptance checklist
- [ ] `/` on fresh phone (4G, incognito): Ramesh workbench interactive <3s, no login, no hero scroll.
- [ ] Baseline strip numbers match verified engine output; collapsed pairs expandable with provenance.
- [ ] Zerodol-P tap → 2 red cards; Dolo-650 → duplication card; reset restores baseline.
- [ ] eGFR 62→26 → Metformin red + HCTZ warning, no new drug added; INR not faked.
- [ ] Sandbox: Digoxin+Amiodarone assessed with provenance; invented name ⇒ UNASSESSED, never green.
- [ ] Backend killed / slowed >2s / garbage: local engine answers, badge honest, demo script uninterrupted.
- [ ] NABH PDF downloads in one click with disclaimer + sign-off + audit log.
- [ ] Grep gates zero; `next build` passes; localhost airplane-mode run passes.
