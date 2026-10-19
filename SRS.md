# Software Requirements Specification (SRS)

**Project:** FormFlex, a wearable sensor system for at-home physical therapy feedback
**Scope of this document:** Software (patient app, PT dashboard, backend, AI layer)
**Standard:** Structured per ISO/IEC/IEEE 29148 (successor to IEEE 830)
**Version:** 0.3 (draft)
**Date:** 2026-10-19
**Team:** C3 (Capstone, Summer II 2026)

---

## Revision history

| Version | Date | Description |
|---|---|---|
| 0.1 | 2026-10-08 | Initial draft covering patient app, PT dashboard, backend, AI layer, mock-data plan, risks, future work |
| 0.2 | 2026-10-08 | Hub-to-phone transport changed from Wi-Fi to BLE (proposed, pending advisor meeting); selected AI stack; de-identification requirements; post-v1 authentication and security hardening; offline store-and-forward; new risks |
| 0.3 | 2026-10-19 | Updated from the first real recordings (P01 baseline and good-form set): three sensors (forearm, upper arm, waist) with raw accel + gyro at 100 Hz; per-rep features computed on the hub and sent as a 38-byte rep event (Appendix C); fault rules rewritten around calibrated angles and tilts, with body lean and incomplete extension added (Appendix D); LLM provider changed to OpenAI (`gpt-5.4-mini`); risks R-01 to R-04 and R-19 revised, R-26 and R-27 added. Firmware hand-off spec: `FIRMWARE_REP_FEATURES.md`. |

---

## 1. Introduction

### 1.1 Purpose
- Define the software requirements for FormFlex: the patient-facing app, the PT-facing web dashboard, the backend, and the AI layer.
- Serve as the shared reference for the team and as input for implementation (including AI-assisted coding sessions).

### 1.2 Scope
- FormFlex tracks the motion of the forearm, upper arm, and waist during a bicep curl using three IMU nodes and a central hub.
- Each rep is classified as correct or faulty, and a form score is produced per rep and per session.
- Patients see immediate, plain-language feedback. PTs see an objective, between-appointment view of adherence and form across their roster.
- Out of scope for this SRS: firmware, hardware design, PCB, power (covered in the Hardware Design section of the proposal; owned by other team members). The one firmware item specified here is the per-rep feature computation and the rep-event format the hub must send (Appendix C), detailed in `FIRMWARE_REP_FEATURES.md`.
- Out of scope for MVP: multi-exercise support, gait analysis, 3D skeleton rendering (stretch), custom ML classifier (stretch), native Android build (stretch).

### 1.3 Definitions, acronyms, abbreviations

| Term | Meaning |
|---|---|
| IMU | Inertial measurement unit. BNO085 in the proposal; current recordings provide raw 3-axis accelerometer (g) and 3-axis gyroscope (deg/s) per node |
| Tilt | Angle of a sensor's limb axis from vertical, from the accelerometer's gravity reading: `acos(-ay / |a|)` |
| Calibration (rest pose) | A few seconds standing still with the arm hanging straight; the hub records rest values that later angles are measured from |
| Rep event | The per-rep feature record the hub sends to the phone (Appendix C) |
| BLE | Bluetooth Low Energy |
| GATT | Generic Attribute Profile (how BLE devices expose data as services and characteristics) |
| PT | Physical therapist |
| PHI | Protected health information (HIPAA) |
| De-identification | Removing or generalizing identifiers so data can no longer reasonably be linked to a person |
| ROM | Range of motion |
| Rep | One full bicep curl repetition |
| Set | A group of reps in one session (about 10) |
| Fault | A detected form error (upper-arm swing, incomplete ROM, incomplete extension, too fast, body lean; Appendix D) |
| Adherence | Sessions completed divided by sessions prescribed in a time window |
| RAG | Retrieval-augmented generation |
| MFA | Multi-factor authentication |
| MVP | Minimum viable product |
| WCAG | Web Content Accessibility Guidelines |

### 1.4 References
- FormFlex Capstone Project Proposal (Team C3, Summer II 2026)
- ISO/IEC/IEEE 29148:2018, Requirements engineering
- HIPAA Privacy and Security Rules (45 CFR Parts 160 and 164), including the Safe Harbor de-identification method (45 CFR 164.514(b)(2)) and Technical Safeguards (45 CFR 164.312)
- NIST SP 800-63B, Digital Identity Guidelines (authentication)
- OWASP ASVS and OWASP MASVS (web and mobile app security verification)
- WCAG 2.2, Level AA
- Kok, Hol, Schön (2017), Using Inertial Sensors for Position and Orientation Estimation
- Athletic Insight, How to Do Dumbbell Curl (form reference used in proposal)
- `FIRMWARE_REP_FEATURES.md` (this repository): CSV findings, feature algorithm, and the 38-byte rep-event layout for the firmware team
- `backend/app/datasource/imu_csv.py` (reference implementation of the per-rep features) and `backend/app/datasource/rep_wire.py` (reference encoder for the rep event)

### 1.5 Document overview
- Section 2: product context, users, constraints
- Section 3: specific requirements (functional, interface, quality, security)
- Section 4: implementation process and phases
- Section 5: mock-data-first strategy
- Section 6: risks and drawbacks
- Section 7: future work, including LLM/agent and RAG options
- Appendices: data model, API outline, hardware data contract, thresholds, traceability, open questions, transport decision

---

## 2. Overall description

### 2.1 Product perspective
- The software sits downstream of the hardware pipeline: three IMU nodes (forearm, upper arm, waist; ESP32-C3) send timestamped accelerometer and gyroscope samples at 100 Hz over BLE to the central hub (STM32F4 + ESP32-C3 bridge).
- **The hub computes per-rep features** (elbow angle range, upper-arm and waist movement from rest, peak rotation rates, duration) and sends one 38-byte rep event per rep (Appendix C). Computing on the hub keeps the per-rep feedback latency low (3.6) and keeps the BLE link to a few bytes per rep. Fault rules and thresholds stay on the phone and backend so they can be tuned without reflashing firmware.
- **Hub-to-phone link: BLE (proposed, replacing Wi-Fi).** The patient app receives rep and session data from the hub over BLE, stores it locally, and uploads to the backend whenever the phone has internet (store-and-forward). Rationale and alternatives are in Appendix G.
- The software is self-contained behind a defined data interface (see 3.5 and Section 5), so it can be built and tested without live hardware.

```
IMU nodes (x3) --BLE--> Hub (STM32F4 + ESP32-C3) --BLE--> Patient app (React Native, iOS)
 raw accel+gyro           per-rep features            faults, score, feedback
 100 Hz                   38 B per rep                
                                                              |  (local queue, uploads when online, HTTPS)
                                                              v
                                            Backend (FastAPI + Postgres + Auth)
                                                  |                  |
                                                  v                  v
                                       AI layer (LLM API)      PT dashboard (web)
```

### 2.2 Product functions (summary)
- Session capture: receive rep and sensor data over BLE, show live and post-session feedback
- Scoring: per-rep fault detection, form score, ROM, rep count
- Progress tracking: session history, trends, adherence
- PT oversight: roster, flags, per-patient detail
- AI assistance: plain-language tips for patients, summaries and copilot for PTs (de-identified inputs only)
- Offline-tolerant sync from phone to backend
- Account and role management: patient vs PT access

### 2.3 User classes and characteristics

| User | Description | Key needs |
|---|---|---|
| Patient | Post-surgery, injury, or neurological rehab. Skews older. Variable tech comfort and reduced mobility. | One-tap start, large readable text, clear pass/fail feedback, minimal steps, no jargon, simple pairing |
| Physical therapist | Manages many patients. Time-constrained. | Instant triage view, trustworthy objective data, drill-down only when needed |
| Developer / admin (team) | Maintains system, seeds mock data, tunes thresholds | Config-driven thresholds, mock data tools, logs |

### 2.4 Operating environment
- Patient app: native iOS build via React Native (Expo with a development build; Expo Go does not support custom BLE modules). Requires a physical iPhone for BLE testing (the iOS Simulator has no Bluetooth). Android is a stretch goal.
- A web fallback for the patient view is **not viable for live BLE sessions on iPhone** (Safari does not support Web Bluetooth). A web patient view would be limited to history and results (no live capture).
- PT dashboard: modern desktop browsers (Chrome, Safari, Edge, Firefox), responsive to tablet. No BLE needed.
- Backend: Python 3.11+ (FastAPI) on Render. Database: Postgres. Auth: Firebase Auth. Web hosting: Vercel.
- AI: LLM API called server-side only (see 3.4).

### 2.5 Design and implementation constraints
- Capstone budget and timeline (four phases, validation by early December).
- Python backend (NumPy/SciPy for signal work).
- Single exercise (bicep curl), three sensors (forearm, upper arm, waist), one hub. The waist sensor is optional in the data contract (the system degrades to no body-lean check without it).
- Hub-to-phone transport is BLE (proposed). The ESP32-C3 is 2.4 GHz only and supports BLE 5, so no 5 GHz or campus Wi-Fi dependency.
- Real patient data is not used. Capstone uses synthetic or de-identified data only. Sensor recordings from team volunteers are stored under participant codes (`P01`, `P02`, ...) in `backend/fixtures/real/`, never by name.
- Hosting tiers used for the capstone are not assumed HIPAA-eligible.
- Hardware data arrives later than software work starts (see Section 5).

### 2.6 Assumptions and dependencies
- The hardware teammate delivers a data feed matching the agreed schema (Appendix C), exposed over BLE GATT, with per-rep features computed on the hub as specified in `FIRMWARE_REP_FEATURES.md`.
- The hub's ESP32-C3 can act as BLE central (to three IMU nodes) and BLE peripheral (to the phone) at the same time (to be verified, see R-19).
- Thresholds are initially set just above the range of recorded good-form reps (currently one participant, P01), then tuned on deliberate bad-form recordings and reviewed with the PT advisor (Kris Dorsey) and the team's anatomy lead.
- Target ROM comes from PT guidance or the patient's unaffected-arm baseline.
- A session is one set of about 10 reps; 8 to 15 reps is supported.
- The phone may be offline during a session; sessions are uploaded later.

---

## 3. Specific requirements

Priority key: **M** = must (MVP / v1 skeleton), **S** = should, **C** = could (stretch). Items tagged **(post-v1)** are scheduled after the v1 skeleton is working (see Phase 8 in Section 4).

### 3.1 Functional requirements: patient app

| ID | Requirement | Pri |
|---|---|---|
| FR-P-01 | The app shall let a patient sign in and see only their own data. | M |
| FR-P-02 | The app shall show a home screen with the patient name, current plan (exercise, limb, week), and a single prominent Start session button. | M |
| FR-P-03 | The app shall guide the patient through device setup: grant Bluetooth permission, pair the hub, put on sensors, and confirm connection status for the forearm node, upper-arm node, waist node, and hub. | M |
| FR-P-04 | The app shall guide a calibration step (stand still with the arm hanging straight for about 3 seconds) and confirm success or ask for retry. The hub computes the rest values (Appendix C). | M |
| FR-P-05 | The app shall display live rep count during a set. | M |
| FR-P-06 | The app shall show immediate per-rep feedback (clean or faulty, with fault type) without requiring the patient to read numbers. | S |
| FR-P-07 | The app shall display session results: reps completed (x/prescribed), form score (0 to 100), average ROM (%). | M |
| FR-P-08 | The app shall display a rep-by-rep breakdown with each rep marked clean or faulty, using color plus a second cue (icon or label). | M |
| FR-P-09 | The app shall display one plain-language tip derived from the most frequent fault in the session. | M |
| FR-P-10 | The app shall list recent sessions (date, reps, form score) and show a simple trend (improving, steady, declining). | M |
| FR-P-11 | The app shall handle BLE connection loss gracefully: keep the session, show a clear message, auto-reconnect, and allow resume or retry. | S |
| FR-P-12 | The app shall allow the patient to review a past session's detail. | S |
| FR-P-13 | The app shall offer audio or vibration cues for rep completion and faults. | C |
| FR-P-14 | The app shall offer a "what changed since last time" plain-language comparison. | C |
| FR-P-15 | The app shall render a 3D arm/skeleton view of the movement (Three.js). | C |
| FR-P-16 | The app shall save each completed session locally and upload it to the backend when internet is available, without user action (store-and-forward). | M |
| FR-P-17 | The app shall show sync state in plain language ("Saved on your phone", "Sent to your therapist"). | S |
| FR-P-18 | The app shall keep the screen awake during an active session. | S |
| FR-P-19 | The app shall explain Bluetooth permission prompts in plain language before the system prompt appears, and provide a recovery path if the patient denied permission. | M |

### 3.2 Functional requirements: PT dashboard

| ID | Requirement | Pri |
|---|---|---|
| FR-T-01 | The dashboard shall let a PT sign in and see only patients assigned to them. | M |
| FR-T-02 | The dashboard shall show a header with PT name and active caseload size. | M |
| FR-T-03 | The dashboard shall show summary cards: average adherence, most common fault across the caseload, count of patients needing attention. | M |
| FR-T-04 | The dashboard shall show a roster table with patient, adherence, form score, common fault, last session. | M |
| FR-T-05 | The dashboard shall visually flag rows that meet attention rules (Appendix D) using color plus a text label or icon. | M |
| FR-T-06 | The dashboard shall support sorting and filtering the roster (e.g., attention first, by fault, by adherence). | S |
| FR-T-07 | The dashboard shall provide a patient detail view: session history, per-rep breakdown, fault frequency over time, ROM trend, adherence over time. | M |
| FR-T-08 | The dashboard shall let a PT add a patient, assign the exercise protocol, and set the prescription (sessions per week, reps per set, target ROM). | M |
| FR-T-09 | The dashboard shall let a PT adjust attention thresholds per patient or globally. | S |
| FR-T-10 | The dashboard shall let a PT add notes to a patient record. | S |
| FR-T-11 | The dashboard shall provide an AI-generated weekly summary per patient (see 3.4). | S |
| FR-T-12 | The dashboard shall provide an AI copilot chat for questions about a patient or the roster. | C |
| FR-T-13 | The dashboard shall let a PT export a patient report (PDF or CSV). | C |
| FR-T-14 | The dashboard shall let a PT invite a patient via a single-use, expiring invite link or code (post-v1 hardening of FR-T-08). | S |

### 3.3 Functional requirements: backend and scoring

| ID | Requirement | Pri |
|---|---|---|
| FR-B-01 | The backend shall expose a REST API (FastAPI) for sessions, patients, prescriptions, metrics, and tips. | M |
| FR-B-02 | The backend shall verify Firebase Auth tokens and enforce role-based access (patient, PT, admin). | M |
| FR-B-03 | The backend shall ingest session data (rep-level results, and optionally raw or per-rep feature data) and persist it. | M |
| FR-B-04 | The backend shall compute per-rep faults and form score from the rep-event features using the rule-based method in Appendix D. The patient app runs the same rules on the phone for immediate results; the backend result is authoritative. | M |
| FR-B-05 | The backend shall compute ROM per rep and session average against the target angle. | M |
| FR-B-06 | The backend shall compute adherence, trends, most common fault, and attention flags. | M |
| FR-B-07 | The backend shall store thresholds and weights as configuration, not hard-coded constants. | M |
| FR-B-08 | The backend shall support a baseline-calibration flow that derives thresholds from a set of known good-form reps. | S |
| FR-B-09 | The backend shall keep identifiers separate from session data (pseudonymous patient ID in data tables, identity mapping in a separate table). | M |
| FR-B-10 | The backend shall write an audit log of access to patient data. | S |
| FR-B-11 | The backend shall allow switching the data source between mock, replay, and live (Section 5). | M |
| FR-B-12 | Session ingestion shall be idempotent: sessions carry a client-generated UUID so retries and delayed uploads from the phone never create duplicates. | M |

### 3.4 Functional requirements: AI layer

#### 3.4.1 Selected AI stack

LangGraph and an LLM provider API are not alternatives: one is an orchestration framework, the other is a model provider. The selection below separates the two decisions.

- **Model provider:** OpenAI API, model `gpt-5.4-mini` (changed from the proposal's Anthropic API in v0.3), accessed through a thin internal `LLMClient` interface (one method for structured generation, one for tool-calling). Calls use Structured Outputs, low reasoning effort, and `store=false`. The Anthropic client remains available, and provider and model are configuration (`LLM_PROVIDER`, `LLM_MODEL`).
- **Patient tips and PT weekly summaries (MVP):** a single structured call per request using the provider SDK directly, with a JSON schema for the output and Pydantic validation. No agent framework. Low reasoning effort. Rule-based fallback always available.
- **PT copilot (stretch):** LangGraph, running a small tool-calling graph (intent, tool calls, answer, guardrail check) with a Postgres-backed checkpointer for conversation state. Chosen over a hand-rolled loop because it provides explicit state, retries, and tracing, and keeps the model provider swappable.
- **RAG (stretch, after MVP):** retrieval exposed as one more tool (`search_knowledge_base`) inside the copilot graph and as optional context for tip generation.
- **Authorization is enforced in the tool layer** using the logged-in PT's identity, never by instructing the model. The model cannot request data outside the PT's roster.

#### 3.4.2 Requirements

| ID | Requirement | Pri |
|---|---|---|
| FR-A-01 | The AI layer shall generate a patient tip from structured session metrics (fault counts, ROM, score, recent trend). | M |
| FR-A-02 | A deterministic rule-based tip (templated by most frequent fault) shall exist as fallback and shall be shown if the AI call fails or is disabled. | M |
| FR-A-03 | The AI layer shall run server-side only; no API keys in clients. | M |
| FR-A-04 | The AI layer shall receive only de-identified inputs built by the allowlist payload builder (see 3.8.2). | M |
| FR-A-05 | The AI layer shall generate a PT-facing weekly summary per patient. | S |
| FR-A-06 | The AI layer shall generate a one-line adherence-drop explanation when adherence declines. | C |
| FR-A-07 | The AI layer shall power a PT copilot (LangGraph) with read-only tools scoped to the PT's roster (see Section 7). | C |
| FR-A-08 | AI output shall be framed as exercise-form guidance, not diagnosis or medical advice, and shall include no treatment changes without PT review. | M |
| FR-A-09 | The core feedback loop (rep classification, scoring) shall not depend on the AI layer. | M |
| FR-A-10 | All LLM calls shall go through the `LLMClient` interface so the provider can be changed by configuration. | M |
| FR-A-11 | AI output shall be schema-validated; invalid or unsafe output shall be discarded and replaced by the rule-based fallback. | M |
| FR-A-12 | AI tips shall be cached per session to limit cost and latency. | S |

### 3.5 External interface requirements

**User interfaces**
- Patient app and PT dashboard per wireframes (Figures 9 and 10 in the proposal), refined per 3.7 (usability and accessibility).

**Hardware / data interface (see Appendix C)**
- IMU nodes to hub: BLE (per proposal). Each sample carries a hub-synced timestamp and 3-axis accelerometer (g) and gyroscope (deg/s) readings for one node at 100 Hz.
- **Hub to phone: BLE GATT (proposed).** The hub exposes a custom service with control, status, and rep-event characteristics. Each completed rep produces one 38-byte little-endian rep-event notification (Appendix C). The phone must negotiate an ATT MTU of at least 41 bytes.
- A raw-sample recording mode (USB serial or a debug characteristic) is needed for data collection and threshold tuning. USB or serial may also be used as a development fallback.

**Software interfaces**
- Firebase Auth (identity, roles)
- Postgres (storage; TimescaleDB optional for raw time series)
- LLM API (tip and summary generation) via `LLMClient`
- BLE library in the patient app (e.g., `react-native-ble-plx`, requires an Expo development build)
- Local on-device database in the app for the offline queue

**Communications**
- BLE (hub to phone), encrypted link (see 3.8.4).
- HTTPS/TLS for all phone/browser to backend traffic.

### 3.6 Performance requirements
- Live rep count and per-rep feedback latency: under 1 second from rep completion on the hub to display. The hub emits the rep event when the elbow angle reaches the bottom of the curl, which adds roughly 100 ms of detection delay plus BLE delivery.
- Session results screen: under 2 seconds after set end (local data; does not wait for upload).
- PT dashboard roster load (up to 50 patients, 90 days of history): under 3 seconds.
- AI tip generation: target under 5 seconds; patient app shows the rule-based tip immediately and upgrades when the AI tip returns.
- Sampling: 100 Hz per node, three nodes (as recorded). The hub-to-phone link carries one 38-byte rep event per rep (about one every 3 to 5 seconds), which is well within BLE capacity.
- Upload of a completed session: eventual (retry with backoff); no data loss across app restarts.

### 3.7 Usability and accessibility requirements

The product shall be visually polished and easy to use, with the older-adult patient as the design baseline.

| ID | Requirement | Pri |
|---|---|---|
| UX-01 | Patient app body text shall be at least 18 px (iOS: respect Dynamic Type); key metrics at least 32 px. | M |
| UX-02 | Color contrast shall meet WCAG 2.2 AA (4.5:1 text, 3:1 large text and UI components). Target AAA for key metrics. | M |
| UX-03 | Touch targets shall be at least 48 x 48 px with generous spacing. | M |
| UX-04 | Color shall never be the only signal. Pair green/red with icons and words (e.g., check "Good" / warning "Elbow out"). | M |
| UX-05 | Each patient screen shall have one primary action. Target 3 taps or fewer from launch to starting a session. | M |
| UX-06 | Language shall be plain and non-technical ("Keep your elbow by your side", not "lateral acceleration exceeded threshold"). | M |
| UX-07 | The app shall support light and dark mode, and respect OS text-size and reduce-motion settings. | S |
| UX-08 | Setup, Bluetooth pairing, and calibration shall use step-by-step screens with illustrations and a visible progress indicator. | M |
| UX-09 | Error states shall explain what happened and what to do next, with a single clear retry action. | M |
| UX-10 | The app shall support VoiceOver / screen readers with meaningful labels. | S |
| UX-11 | Visual design shall be clean and modern: consistent spacing scale, restrained palette, clear hierarchy, subtle motion only for feedback. | M |
| UX-12 | The PT dashboard shall favor scannability: triage first, details on demand, consistent table layout, keyboard navigable. | M |
| UX-13 | The patient shall not need to read numbers to know how they did; a headline summary ("Great session" / "Almost there, watch your elbow") shall lead the results screen. | M |
| UX-14 | Usability testing with at least a few older-adult participants (or proxies such as family members) shall be performed before final demo. | S |
| UX-15 | Pairing shall be a one-time step; afterwards the app shall reconnect to the hub automatically when it is nearby and powered on. | M |
| UX-16 | Login and account recovery shall be simple for older adults (clear instructions, large inputs, show/hide password, no unexplained jargon), without weakening security (see 3.8.3). | M |

### 3.8 Security and privacy requirements

#### 3.8.1 Baseline (required for the v1 skeleton)

| ID | Requirement | Pri |
|---|---|---|
| SEC-01 | All data in transit over TLS; data at rest encrypted (provider default at minimum). | M |
| SEC-02 | Role-based access enforced in the backend, not only the UI. | M |
| SEC-03 | Capstone uses synthetic or de-identified data only. Real PHI shall not be stored on non-HIPAA-eligible tiers. | M |
| SEC-04 | Identity data kept separate from session data (pseudonymous IDs). | M |
| SEC-05 | No identifiers sent to the LLM (see 3.8.2). | M |
| SEC-06 | Secrets (API keys) stored in environment configuration, never in client code or repo. | M |
| SEC-07 | Audit logging of PT access to patient records. | S |
| SEC-08 | A production deployment would require a HIPAA compliance review, signed BAAs with all vendors that touch PHI, and audit/encryption infrastructure beyond capstone scope. | M |
| SEC-09 | v1 login: Firebase email and password, email verification, role set server-side (custom claims), token verified on every backend request. | M |
| SEC-10 | Data stored locally on the phone (offline queue) shall use iOS data protection and shall not contain direct identifiers. | M |

#### 3.8.2 De-identification of data (privacy)

Any data sent to a third-party LLM shall be de-identified. The payload design follows the HIPAA Safe Harbor identifier categories (names, geographic detail, dates other than year, contact details, record numbers, device identifiers, and so on) as a checklist. De-identification reduces risk; it is not by itself a claim of HIPAA compliance.

| ID | Requirement | Pri |
|---|---|---|
| DEID-01 | LLM inputs shall be built by an **allowlist payload builder**: a typed schema containing only numeric and enumerated fields (e.g., fault counts, ROM %, score, trend, week of program). Anything not in the schema cannot be sent. | M |
| DEID-02 | No names, emails, phone numbers, addresses, account IDs, device IDs, or Firebase UIDs shall appear in any prompt. The backend re-associates the response to the patient after the call. | M |
| DEID-03 | Calendar dates shall be replaced with relative values (session number, week of program, days since last session). Age, if ever used, shall be a band (e.g., 65 to 74). | M |
| DEID-04 | Free text from users (e.g., PT notes, patient comments) shall not be sent to the LLM in MVP. If added later, it shall pass through a PII scrubber and PT review first. | M |
| DEID-05 | LLM output shall be scanned for identifier patterns (emails, phone numbers, names from the identity table) and discarded if matched. | S |
| DEID-06 | Prompts and responses shall be logged only in their de-identified form. No PHI in application logs, error trackers, or analytics. | M |
| DEID-07 | Only the provider's API (not consumer chat products) shall be used. Data retention, training-use terms, and BAA availability shall be confirmed in writing before any real data is used; the review date shall be recorded in this document. | M |
| DEID-08 | Automated tests shall inject canary identifiers into test records and assert they never appear in any outgoing LLM payload or log line. | M |
| DEID-09 | The identity-mapping table shall be separate from session tables, with stricter access. | M |

#### 3.8.3 Authentication and account security (post-v1 hardening)

Build the v1 skeleton with SEC-09 only, then add the following (Phase 8).

| ID | Requirement | Pri |
|---|---|---|
| AUTH-01 | MFA shall be required for PT accounts and offered to patients (TOTP or SMS; confirm the Firebase plan required for MFA). | S (post-v1) |
| AUTH-02 | The patient app shall support Face ID / Touch ID for re-entry, with tokens held in the iOS Keychain (secure store), never in plain app storage. | S (post-v1) |
| AUTH-03 | Session timeouts: PT dashboard auto-logoff after about 15 minutes of inactivity; patient app requires biometric or passcode after backgrounding beyond a set interval; absolute maximum session lifetime enforced. | S (post-v1) |
| AUTH-04 | Password policy per NIST SP 800-63B: minimum length (8+; longer encouraged), allow paste and passphrases, block common or breached passwords, no forced periodic rotation, no arbitrary composition rules. | S (post-v1) |
| AUTH-05 | Rate limiting and throttling on login, password reset, and token endpoints; enable Firebase App Check to reduce abuse from non-genuine clients. | S (post-v1) |
| AUTH-06 | Patient-to-PT linking only by PT invite (single-use, expiring link or code). Patients cannot choose or search for a PT. Unlink and re-link flows exist. | S (post-v1) |
| AUTH-07 | Account recovery designed for older adults: email reset link, PT-assisted reset (PT can trigger a reset email but can never see or set a password), clear plain-language steps. | S (post-v1) |
| AUTH-08 | Admin can disable accounts and revoke refresh tokens; sensitive actions re-check token revocation. | S (post-v1) |
| AUTH-09 | Audit log of logins, failed logins, role changes, invites, and PT access to patient data; append-only, with a defined retention period. | S (post-v1) |
| AUTH-10 | Object-level authorization tests (e.g., patient A requesting patient B's session) run in CI to catch broken access control. | S (post-v1) |
| AUTH-11 | First-login consent screen and privacy notice (what is collected, who sees it, how the AI tip is generated); data export and deletion request flow. | S (post-v1) |
| AUTH-12 | Mapping to HIPAA Technical Safeguards: unique user identification, automatic logoff, audit controls, person/entity authentication, transmission security (45 CFR 164.312). | S (post-v1) |

#### 3.8.4 Device and BLE security

| ID | Requirement | Pri |
|---|---|---|
| BLE-SEC-01 | Hub-to-phone link shall use LE Secure Connections with bonding (encrypted link). Pairing mode is enabled only after a physical action on the hub (e.g., button press) so nearby devices cannot pair on their own. | S |
| BLE-SEC-02 | Each hub has a unique device ID registered to one patient account. The backend rejects sessions from unregistered or mismatched devices. | S |
| BLE-SEC-03 | The hub shall not store or transmit patient identity (name, account ID). It identifies itself only by a device ID. | M |
| BLE-SEC-04 | Rep events include a sequence number so replayed or duplicated events are detected; message authentication (e.g., per-device key) is optional. | S |
| BLE-SEC-05 | Signed firmware updates (future). | C |

#### 3.8.5 Application and server hardening (post-v1)
- Secure HTTP headers, strict CORS allowlist, CSRF protection if cookies are used
- Parameterized queries via ORM; input validation with Pydantic on every endpoint
- Dependency scanning in CI (pip-audit, npm audit, Dependabot)
- Secrets in the host's secret manager; separate keys per environment
- Least-privilege database roles; encrypted backups
- No PHI in crash reports or analytics; mask sensitive screens in the iOS app switcher
- Checklist-based review against OWASP ASVS (web/API) and MASVS (mobile)

### 3.9 Reliability and maintainability
- REL-01: A failed AI call shall never block session results (fallback tip).
- REL-02: Dropped packets or reps shall be detectable (sequence numbers) and surfaced, not silently ignored.
- REL-03: Thresholds, weights, and attention rules live in config for tuning without code changes.
- REL-04: A session completed offline shall survive app restarts and sync later without duplication (FR-B-12).
- MNT-01: Code organized so the data source, scoring engine, AI layer, and sync layer are independent modules with clear interfaces.
- MNT-02: Unit tests for scoring and metric calculations using fixture reps (good and faulty), including real recordings from `backend/fixtures/real/`.
- MNT-03: The per-rep feature algorithm has one reference implementation (`imu_csv.py`). Firmware output shall match it on the shared recordings, and the rep-event encoding shall match the shared test vectors (`FIRMWARE_REP_FEATURES.md`).

### 3.10 Other requirements
- Legal/ethical: product is a form-feedback aid, not a diagnostic or treatment device. UI copy shall avoid medical claims.

---

## 4. Implementation process

### 4.1 Approach
- Iterative, contract-first, mock-data-first.
- Define the data contract and scoring spec first, build against simulated data, swap in hardware data when available.
- Build the v1 skeleton end to end (mock data to scoring to backend to both dashboards to rule-based tips), then layer on AI, live hardware, and security hardening.

### 4.2 Phases

| Phase | Focus | Deliverables |
|---|---|---|
| 0. Foundations | Repo, environments, schema, API contract, design tokens | Repos, CI, DB schema, OpenAPI spec, Appendix C schema agreed with hardware teammate, `LLMClient` interface stub |
| 1. Data and scoring (mock) | Data source abstraction, simulator, scoring engine | `MockSource` + `ReplaySource`, scoring module with unit tests, seeded personas |
| 2. Backend | Auth (baseline), sessions, metrics, attention rules, idempotent ingestion | FastAPI service, Postgres, Firebase Auth integration, endpoints for both dashboards |
| 3. Patient app | Setup, session, results, history, offline queue | React Native app against mock data (in-app simulator mode), accessibility pass |
| 4. PT dashboard | Roster, detail, prescription | Next.js app against same backend |
| 5. AI layer | Tips and weekly summaries | Rule-based fallback, then LLM-backed tips with allowlist de-identification, schema validation, canary tests |
| 6. Hardware integration | Swap mock for live BLE | `LiveSource` adapter over BLE GATT, calibration flow, threshold tuning on real reps |
| 7. Validation and polish | Real-data tuning, usability testing, demo | Tuned thresholds, test report, demo script |
| 8. Security hardening (after v1 skeleton) | Section 3.8.3 to 3.8.5 | MFA, biometric re-entry, timeouts, invites, audit log, IDOR tests, consent flow, BLE pairing hardening |
| 9. Stretch | Copilot, RAG, 3D skeleton, ML | LangGraph copilot, knowledge base, other stretch items |

Phases 8 and 9 can overlap with 6 and 7 depending on hardware timing; Phase 8 must complete before any non-synthetic data is used.

### 4.3 Suggested build order (within phases)
1. Schema and API contract
2. Scoring engine with fixtures
3. Mock data generator and seeds
4. Backend endpoints (including idempotent ingestion)
5. PT dashboard roster (fastest visible win, validates data model)
6. Patient results screen, then history, then session and setup flow (against the in-app simulator)
7. Offline queue and sync
8. Rule-based tips, then LLM tips
9. BLE live adapter
10. Security hardening pass

### 4.4 Testing strategy
- Unit: scoring, ROM, adherence, attention rules (fixture-driven)
- Integration: ingest to score to store to API to UI using mock streams
- Fault-injection: simulated elbow flare, incomplete ROM, dropped packets, BLE disconnects, offline uploads
- Privacy: canary-identifier tests on LLM payloads and logs (DEID-08)
- Security: object-level authorization tests in CI (AUTH-10), dependency scanning
- Usability: task-based tests (pair the hub, start a session, find last score, understand a tip) with older-adult participants or proxies
- Hardware validation: compare classifier output against labeled video of known good and bad reps
- Feature extraction: `imu_csv.py` run on every recording in `backend/fixtures/real/` (good-form sets must score clean with default thresholds)
- Wire format: the same rep-event test vectors are checked by the backend encoder, the app decoder, and the firmware encoder

### 4.5 Tooling suggestions
- Repo: GitHub, branch protection, CI for lint and tests
- Backend: FastAPI, Pydantic, SQLAlchemy/Alembic, pytest
- Patient app: React Native (Expo development build), `react-native-ble-plx`, local database for the offline queue, secure storage for tokens
- PT dashboard: Next.js on Vercel; shared TypeScript types generated from the OpenAPI spec
- AI: OpenAI SDK behind `LLMClient` (Anthropic SDK also supported); LangGraph for the stretch copilot
- Design: design tokens (color, spacing, type scale) defined once, reused across app and web

---

## 5. Mock-data-first strategy

The hardware data feed is being built separately. Software proceeds on simulated data behind a stable interface.

### 5.1 Principles
- One interface, three sources: `MockSource` (generated), replay (`ReplaySource` for rep-event JSONL, `ImuCsvSource` for raw IMU recordings), `LiveSource` (hardware over BLE).
- Switching is a config flag (FR-B-11); no UI or scoring code changes.
- The mock feed uses the same schema as the real feed (Appendix C), so integration is an adapter swap.
- Because the iOS Simulator has no Bluetooth, the patient app includes an **in-app simulator mode** that emits mock rep events through the same interface the BLE adapter will use. Real BLE is tested on a physical iPhone once hardware is available.

### 5.2 Mock generator
- Generates rep events directly (the features the hub sends), about 10 reps per set. Good-form ranges come from P01's recording: 3.5 to 6.1 s per rep, peak elbow 127 to 141 degrees, upper arm moving 5 to 17 degrees and waist 1.5 to 10 degrees from rest.
- Fault injection parameters (ranges are estimates until bad-form recordings exist):
  - Upper-arm swing or elbow flare: upper-arm tilt from rest 22 to 38 degrees.
  - Incomplete ROM: peak elbow 55 to 75 percent of target. Incomplete extension: bottom of the curl 32 to 50 degrees.
  - Too fast: rep under 1.2 s, forearm rotation rate above 250 deg/s.
  - Body lean: waist tilt from rest 17 to 28 degrees.
  - Dropped packets, BLE disconnects, and offline uploads.
- Seeded personas matching the wireframes (e.g., consistent adherer with occasional elbow flare, low-adherence patient with incomplete ROM) plus 4 to 8 weeks of session history for trend views.

### 5.3 Replay
- As soon as the hardware teammate has any real recording, add it as a replay fixture and validate scoring against it.
- **Status (2026-10-19):** first recordings received from participant P01: a 67 s baseline (standing still) and a 56 s set of 10 good-form curls. Both are in `backend/fixtures/real/`, read by `ImuCsvSource`. All 10 reps are detected and score clean with the default thresholds. Findings are in `FIRMWARE_REP_FEATURES.md`.
- Keep real and synthetic fixtures separate and labeled. Name real recordings by participant code and contents (`P02_swing.csv`), and record a baseline for every participant and sensor placement.

### 5.4 Hand-off checklist for live integration
- Hub sends per-rep features as the 38-byte rep event (Appendix C, decided in v0.3). Confirm firmware output matches `imu_csv.py` on the shared recordings and the encoding matches the test vectors.
- Confirm the GATT service layout, negotiated MTU, and payload encoding (Appendix C).
- Confirm timestamp units, sequence numbers, sensor axis orientation (the y-axis must run along the limb), and the calibration procedure.
- Confirm the hub can hold three central links (nodes) and one peripheral link (phone) at once (R-19).
- Run the same fixture tests against recorded live data and retune thresholds.

---

## 6. Risks and potential drawbacks

| ID | Risk / hump | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| R-01 | **Data-flow mismatch.** Proposal says the hub classifies in firmware and sends only rep count and accuracy, but the app is also described as doing joint-angle math, ROM, and AI tips, which need per-rep features or raw data. | Low (was High) | High | **Resolved in v0.3:** the hub computes per-rep features and sends the 38-byte rep event (Appendix C). Fault decisions stay on the phone and backend. Remaining risk is implementation divergence (R-27). |
| R-02 | **Fault coverage vs sensor placement.** Back bending (listed in the proposal's form score) is not observable with only forearm and upper-arm sensors. | Medium (was High) | Medium | A waist sensor now exists, so body lean is detected from waist tilt (Appendix D). It measures tilt from vertical only, so it detects leaning but cannot tell back arching from hip sway. |
| R-03 | **Angle accuracy.** Double integration drifts, so it is not used. Current recordings have no on-chip orientation output, so angles come from accelerometer tilt. | Medium | Medium | No integration is used. Tilt from gravity is accurate when moving slowly: in P01's data, motion acceleration was under 0.04 g for 95 percent of samples, so the tilt error is about 2 degrees. Upgrade path: a complementary filter with the gyro, or BNO085 on-chip fusion. The rep-event format does not change either way. See R-26. |
| R-04 | **Threshold generalization.** Thresholds calibrated on a few people may misclassify others (different speeds, weights, arm lengths, impaired movement). Current defaults come from one participant's good form only. | High | High | Per-session rest calibration, configurable thresholds (global and per patient), PT review, deliberate bad-form recordings from several participants, labeled video. |
| R-05 | **Patient population differs from healthy testers.** Rehab patients move slowly, asymmetrically, with compensations; "correct" may look different. | Medium | High | Test with slow-movement data, allow PT-adjustable targets, avoid hard pass/fail messaging for early rehab. |
| R-06 | **Sensor placement and calibration errors by older users.** Straps rotated or misplaced, pose not held, leading to wrong angles. | High | High | Illustrated setup, calibration quality check with retry, placement markings on bands, sanity checks (angle in plausible range). |
| R-07 | **Time sync and packet loss between nodes.** Misaligned forearm/bicep samples break the comparison. | Medium | High | Hub-relative timestamps, sequence numbers, drop detection, reject or flag sets with high loss. |
| R-08 | **Transport choice (Wi-Fi vs BLE).** Direct Wi-Fi to the hub can leave the phone without internet access, the ESP32 is 2.4 GHz only, and campus networks may use 5 GHz, enterprise authentication, or client isolation. BLE avoids these but adds phone-side BLE handling and 2.4 GHz interference. | High | High | Proposed: BLE hub-to-phone with store-and-forward upload (Appendix G). Confirm with advisor at the Thursday meeting. Keep USB or serial as a dev fallback. |
| R-09 | **Platform fit.** Vercel hosts the PT web dashboard, not the mobile app. The iOS app needs its own build and distribution path (TestFlight). A web fallback cannot do live BLE on iPhone. | Medium | Medium | Host the PT dashboard on Vercel; build the patient app with Expo development builds (EAS) and distribute via TestFlight; limit any web patient view to history and results. |
| R-10 | **Privacy and LLM data handling.** The proposal states the provider trains on inputs and refers to a "local instance"; this should be verified. API data-use terms differ from consumer products, and the hosted model is not run locally. | Medium | High | Re-check the provider's current commercial data terms, de-identify all prompts regardless (3.8.2), correct the proposal text, plan BAA/HIPAA review for any real deployment. |
| R-11 | **HIPAA scope creep.** Real clinic use triggers full compliance (BAAs, audit, encryption, breach process). | Low (capstone) | High (if deployed) | Synthetic data only; document the path to compliance; avoid claims of HIPAA compliance. |
| R-12 | **LLM output quality and safety.** Hallucinated or overly medical advice, or tips that contradict the PT's plan. | Medium | High | Structured inputs only, constrained prompts, schema validation, no diagnosis, rule-based fallback, PT-visible tips, evals on a test set of sessions. |
| R-13 | **Alert fatigue and false flags on the PT dashboard.** Too many red rows get ignored. | Medium | Medium | Tunable thresholds, clear criteria, show why a patient is flagged. |
| R-14 | **Red/green reliance.** Red-green color deficiency is common. | Medium | Medium | UX-04: icons and text with color. |
| R-15 | **Scope and schedule.** Two apps, backend, AI, security hardening, and hardware integration within about two months. | High | High | Strict MVP cuts: rule-based first, AI tips second; copilot, RAG, 3D skeleton, ML as stretch; security hardening after the v1 skeleton but before real data. |
| R-16 | **Mobile build overhead.** React Native with native BLE modules and iOS signing slows small teams; Expo Go cannot be used. | Medium | Medium | Set up the Expo development build and TestFlight early (Phase 0 or 3); keep in-app simulator mode so most UI work does not need hardware. |
| R-17 | **Battery and session length.** 150 mAh cells may limit runtime; sessions interrupted mid-set. | Medium | Medium | Resume or discard partial sets cleanly, show battery state if the hub reports it. |
| R-18 | **Validation gap.** Without a ground truth (video, PT labels), accuracy claims are weak. | Medium | High | Record labeled sets (good and deliberate faults), report precision/recall per fault, involve PT advisor in labeling. |
| R-19 | **Hub BLE role load.** The hub's ESP32-C3 must be central to three IMU nodes and peripheral to the phone at once. | Medium | High | Verify concurrent connection support early with a bench test; fallback: phone connects to nodes directly (harder time sync) or hub batches and sends results at set end. |
| R-20 | **BLE permission and pairing friction.** iOS Bluetooth permission prompts, pairing, and reconnects can confuse older users. | High | High | Plain-language pre-permission screen (FR-P-19), one-time pairing with auto-reconnect (UX-15), clear status indicator, usability testing. |
| R-21 | **iOS BLE reliability.** Connections can drop when the phone locks or the app backgrounds. | Medium | Medium | Keep screen awake during sessions (FR-P-18), buffer rep events on the hub and resync, auto-reconnect. |
| R-22 | **Offline sync issues.** Duplicate or lost sessions when uploads retry or the app is killed. | Medium | Medium | Client-generated session UUIDs, idempotent ingestion (FR-B-12), durable local queue, sync-state UI. |
| R-23 | **De-identification gaps.** Identifiers leaking into prompts or logs via free text, debug logging, or future features. | Medium | High | Allowlist payload builder, no free text in MVP, canary tests, log review (3.8.2). |
| R-24 | **Agent framework overhead.** LangGraph adds a learning curve and dependency for a stretch feature. | Medium | Low | Use it only for the copilot; keep tips and summaries as plain structured calls; keep `LLMClient` abstraction. |
| R-25 | **Security work crowded out.** Hardening deferred past v1 may get squeezed by schedule. | Medium | High | Make Phase 8 a gate before any non-synthetic data or external demo; keep baseline SEC-09 in v1. |
| R-26 | **Accelerometer-tilt limits.** (1) Tilt measures how far a limb is from vertical but not in which direction, so forward swing and outward flare look the same. (2) Elbow angle = difference of two tilts, which assumes the curl stays in one vertical plane. (3) Motion acceleration adds error that grows with speed. | Medium | Medium | Acceptable for flagging at rehab speeds. Use direction-agnostic fault wording ("keep your elbow by your side"). Add gyro fusion if bad-form data shows misclassification. |
| R-27 | **Firmware and reference diverge.** The hub's C implementation of the features could drift from `imu_csv.py` (filtering, segmentation edge cases, float handling), so phone results would not match what was tuned in Python. | Medium | High | One reference implementation. Shared recordings with expected per-rep outputs. Byte-level test vectors for the rep event. The firmware team runs both before each release (`FIRMWARE_REP_FEATURES.md`). |

---

## 7. Future work

### 7.1 Improving the LLM / agent: what to feed it

Current MVP input: structured per-session metrics (fault counts, ROM, score, short trend), de-identified per 3.8.2. Candidate additions for better insight:

- **Per-rep features** (elbow range, upper-arm and waist movement from rest, peak rotation rates, rep duration; later time-to-peak and symmetry between up and down phases)
- **Fatigue signature** (rep quality or speed change from rep 1 to rep 10)
- **Longitudinal context** (last 4 to 8 sessions: score, ROM, fault frequency, adherence; relative time only)
- **Prescription context** (protocol, week of rehab, target ROM, sessions per week, weights used)
- **Baseline comparison** (patient vs own unaffected arm vs own past best)
- **PT notes and goals** (only after PII scrubbing and PT review, see DEID-04)
- **Reference knowledge** (curl technique, common compensations, rehab progression, contraindications), supplied via RAG (7.2)
- **Cohort context** (age band, post-op stage), only if de-identified and with enough data to be meaningful

### 7.2 RAG vs no RAG

| Option | When it fits | Notes |
|---|---|---|
| Structured prompt only (MVP) | Single exercise, well-defined faults | Cheapest, most predictable. Start here. |
| RAG over curated documents | Tips need grounding in PT guidelines, exercise library, research | Add once there is a curated corpus (e.g., PT library recommended by the advisor). Return source tags with tips. |
| Tool-calling agent over the database (LangGraph) | PT copilot answering open questions ("who regressed this week?") | Read-only tools scoped to the PT's roster, authorization enforced in the tool layer. Often more valuable than RAG for patient-specific questions. |
| Fine-tuning | Large labeled dataset, stable task | Not justified at capstone scale. |

Selected path:
1. Structured prompts through `LLMClient` with rule-based fallback (MVP).
2. Small RAG over a curated exercise and form knowledge base for tip grounding.
3. LangGraph tool-calling copilot for PTs with read-only tools.
4. Evaluate whether an ML rep classifier adds value once labeled data exists (it reuses the same per-rep feature pipeline).

### 7.3 Candidate agent tools (read-only, de-identified, scoped to the PT's roster)
- `get_session(session_id)`: rep-level breakdown
- `get_patient_trend(patient_id, window)`: score, ROM, adherence over time
- `compare_to_baseline(patient_id)`: against unaffected-arm or personal best
- `list_attention_patients(pt_id)`: flagged roster with reasons
- `search_knowledge_base(query)`: RAG retrieval over curated documents
- `get_prescription(patient_id)`: plan, targets, schedule

### 7.4 AI features beyond MVP
- Weekly PT recap (what changed, what to focus on)
- Adherence-drop explanations (patterns before a patient stops)
- Smart triage ranking (adherence + trend + recency, with reasons)
- Natural-language roster queries
- Patient "what changed" explainers
- Personalized cue style (short and direct vs encouraging)
- Evaluation harness: fixed set of sessions with expected tip themes; check for unsafe or off-plan advice

### 7.5 AI safety and quality guardrails
- De-identified inputs only (allowlist payload builder); no free text from patients to the model in MVP.
- No diagnosis, no medication or treatment changes; escalate pain or injury mentions to "contact your PT".
- Show PTs what the model saw and said; allow PT override or disable.
- Log prompts and outputs (de-identified) for evaluation.
- Cost and latency limits; cache tips per session.

### 7.6 Product and system future work
- Additional exercises and joints (modular exercise definitions: sensors, faults, thresholds, target angles)
- Optional ML classifier trained on labeled reps
- 3D arm/skeleton visualization (Three.js) as a PT and patient feedback view
- Real-time haptic cue from the hub
- Android app (BLE via the same library)
- Clinic integrations (EHR export), subject to compliance work
- Multi-clinic and admin roles
- Voice-guided sessions for low-vision and low-dexterity users
- Signed firmware updates

---

## Appendix A: Data model (draft)

| Table | Key fields |
|---|---|
| `users` | id, role (patient/pt/admin), auth_uid |
| `patient_identity` | patient_id (pseudonymous), name, contact (kept separate, restricted) |
| `patients` | id (pseudonymous), pt_id, protocol_id, start_date |
| `devices` | device_id, patient_id, registered_at, status |
| `invites` | id, pt_id, code_hash, expires_at, used_at |
| `prescriptions` | patient_id, exercise, limb, sessions_per_week, reps_per_set, target_rom_deg |
| `sessions` | id (client-generated UUID), patient_id, device_id, started_at, duration, reps_completed, form_score, avg_rom_pct, source (mock/replay/live) |
| `reps` | id, session_id, index, duration_ms, peak_elbow_deg, min_elbow_deg, rom_pct, upper_arm_tilt_dev_deg, waist_tilt_dev_deg (nullable), forearm_peak_gyro_dps, upper_arm_peak_gyro_dps, faults[], score |
| `tips` | session_id, text, source (rule/ai), created_at |
| `thresholds` | scope (global/patient), name, value |
| `pt_notes` | patient_id, pt_id, note, created_at |
| `audit_log` | actor_id, patient_id, action, timestamp |

## Appendix B: API outline (draft)

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/sessions` | Ingest a completed session (idempotent on session UUID) |
| GET | `/patients/{id}/sessions` | Session history |
| GET | `/sessions/{id}` | Session detail with rep breakdown |
| GET | `/patients/{id}/summary` | Trend, adherence, common fault |
| GET | `/pt/roster` | Roster with metrics and flags |
| POST | `/pt/patients` | Add patient and prescription |
| POST | `/pt/invites` | Create single-use patient invite (post-v1) |
| POST | `/devices/register` | Bind a hub device ID to a patient |
| PATCH | `/patients/{id}/prescription` | Update plan |
| GET/PATCH | `/thresholds` | View and tune thresholds |
| POST | `/sessions/{id}/tip` | Generate or refresh tip |
| GET | `/patients/{id}/weekly-summary` | AI summary for PT |
| POST | `/copilot/query` | PT copilot (stretch) |
| POST | `/dev/mock/session` | Generate mock session (dev only) |

## Appendix C: Data contract with hardware (proposed, revised v0.3)

Full detail, algorithm, and test vectors: `FIRMWARE_REP_FEATURES.md`.

**Raw sample (node to hub, and the recording CSV format):**
- Hub-synced timestamp; for each node (forearm, upper arm, waist): accelerometer x, y, z in g and gyroscope x, y, z in deg/s; 100 Hz.
- Sensor mounting: the y-axis runs along the limb, so `ay` is about -1 g when the limb hangs straight down.
- Recording CSV columns: `label, t_s, {fore,bicep,waist}_{ax,ay,az,gx,gy,gz}` (`bicep` is the upper-arm node). Precomputed tilt and elbow columns may be present and are ignored.

**Per-rep event (hub to phone): calibrated features, 38 bytes, little-endian, one BLE notification per rep:**

| Offset | Type | Field | Meaning |
|---|---|---|---|
| 0 | u16 | `seq` | Notification counter, for duplicate detection (BLE-SEC-04) |
| 2 | u16 | `rep_index` | 0-based rep number within the set |
| 4 | u32 | `t_start_ms` | Rep start, ms since the set started |
| 8 | u32 | `t_end_ms` | Rep end (bottom of the curl) |
| 12 | f32 | `peak_elbow_deg` | Highest elbow angle (0 = arm straight) |
| 16 | f32 | `min_elbow_deg` | Lowest elbow angle in the rep |
| 20 | f32 | `upper_arm_tilt_dev_deg` | Largest upper-arm tilt change from rest |
| 24 | f32 | `waist_tilt_dev_deg` | Largest waist tilt change from rest; NaN if there is no waist node |
| 28 | f32 | `forearm_peak_gyro_dps` | Peak forearm rotation rate |
| 32 | f32 | `upper_arm_peak_gyro_dps` | Peak upper-arm rotation rate |
| 36 | u16 | `packets_dropped` | Missing samples during the rep |

The phone and backend convert it to the JSON form used by the API (`RepEvent` in `backend/app/schemas.py`). The hub sends features only, not faults or scores.

**Proposed BLE GATT layout (hub as peripheral):**

| Characteristic | Properties | Content |
|---|---|---|
| Device info | read | Device ID, firmware version, protocol version (rep-event layout version = 1) |
| Control | write | Start set, stop set, start calibration, reset |
| Status | notify | Node connection states (forearm, upper arm, waist), calibration result, battery, error codes |
| Rep event | notify | 38-byte rep event above |
| Session summary | read / notify | Rep count, session end marker |

UUIDs, the status encoding, and control opcodes are to be defined jointly with the hardware teammate.

## Appendix D: Scoring and flagging rules (initial, configurable)

**Calibration (hub, at the start of each session):** with the patient standing still and the arm hanging straight for about 3 seconds, record the median elbow angle (rest offset; P01 measured 13.6 degrees because the sensors are not mounted perfectly), the upper-arm rest tilt, and the waist rest tilt.

**Angles (hub, every sample):** `tilt = acos(-ay / |a|)` per node; `elbow = |forearm tilt - upper-arm tilt| - rest offset`, floored at 0.

**Rep detection (hub, streaming):** smooth the elbow angle with a causal 9-sample (90 ms) moving average. While idle, the rep's start is the last sample within 2 degrees of the lowest angle since the previous rep, which is when the lift begins. The rep is confirmed when the angle rises above 55 degrees. It ends at the bottom of the curl: after falling below 25 degrees, the first sample that is not lower than the one before it ends the rep, at that previous sample. Partial reps at the end of a set are dropped. The algorithm keeps constant memory (`RepExtractor` in `imu_csv.py`).

**Faults (phone and backend, from the rep-event features):**

| Fault | Rule | Default | P01 good form |
|---|---|---|---|
| Upper-arm swing / elbow flare | `upper_arm_tilt_dev_deg` above the limit | 20 degrees | 5.4 to 17.2 degrees |
| Incomplete ROM | `peak_elbow_deg` below a percentage of target | 80 percent | 127 to 141 degrees (target 130) |
| Incomplete extension | `min_elbow_deg` above the limit | 25 degrees | 0 to 6.7 degrees |
| Too fast | rep shorter than the limit, or `forearm_peak_gyro_dps` above the limit | 1.2 s, 250 deg/s | 3.5 to 6.1 s, 104 to 163 deg/s |
| Body lean | `waist_tilt_dev_deg` above the limit (skipped if there is no waist node) | 15 degrees | 1.5 to 9.7 degrees |

Defaults sit just above one participant's good form and are provisional until deliberate bad-form recordings exist. They are configuration (`scoring_defaults.json`), overridable globally or per patient (FR-T-09).

**Rep score:** `100 - sum(weight_f x fault_f)` with weights in config (swing 30, incomplete ROM 30, incomplete extension 15, too fast 15, body lean 20); floor at 0. Session form score = mean of rep scores.

**ROM:** per rep, `peak_elbow_deg / target_rom_deg`; session average = mean across reps.

**Adherence:** `sessions_completed / sessions_prescribed` over the window (default 7 days; also 28-day view).

**Trend:** percent change in average session score, recent week vs prior comparison period.

**Most common fault:** fault type with the highest count of flagged reps across the patient's recent sessions (caseload-level: across all patients' recent sessions).

**Needs attention (initial defaults, to be reviewed with PT advisor):**
- Adherence below 50 percent over the last 7 days, or
- Average form score below 65 over the last 3 sessions, or
- No session in 5 or more days, or
- Declining score trend over 3 consecutive sessions

## Appendix E: Requirements traceability (summary)

| Need (from proposal and team discussion) | Requirements |
|---|---|
| Patients get immediate, interpretable feedback | FR-P-05 to FR-P-10, FR-A-01, UX-06, UX-13 |
| PT sees objective between-session data | FR-T-03 to FR-T-07, FR-B-06 |
| Adherence visibility | FR-B-06, FR-T-03, FR-T-04 |
| Rule-based classification (ML deferred) | FR-B-04, Appendix D, Section 7.2 |
| GenAI tips and PT copilot | FR-A-01 to FR-A-12, 3.4.1, Section 7 |
| Privacy: de-identified data to LLM | DEID-01 to DEID-09, SEC-04, SEC-05, FR-B-09 |
| HIPAA awareness | SEC-01 to SEC-10, AUTH-12 |
| Secure login (later) | SEC-09, AUTH-01 to AUTH-12, Phase 8 |
| Easy for older patients | UX-01 to UX-16, FR-P-19 |
| Hardware not ready | Section 5, FR-B-11 |
| Low-latency per-rep feedback from the hub | 2.1, 3.6, Appendix C, MNT-03, R-27, `FIRMWARE_REP_FEATURES.md` |
| Wi-Fi vs BLE concern (phone loses internet, 2.4 GHz only, campus 5 GHz) | Appendix G, FR-P-16, FR-B-12, BLE-SEC-01 to BLE-SEC-05, R-08, R-19 to R-22 |

## Appendix F: Open questions
- Advisor input (Thursday meeting): confirm BLE as the hub-to-phone transport, or alternatives.
- ~~What does the hub send over BLE?~~ Decided in v0.3: per-rep features, 38-byte rep event (Appendix C). Owner to implement: firmware team.
- Can the hub's ESP32-C3 hold three central links and one peripheral link reliably? Owner: hardware teammate (bench test).
- Negotiated MTU (must be at least 41 bytes) and GATT UUIDs, status encoding, control opcodes. Owner: hardware teammate with app owner.
- Which IMU is in use, and is on-chip orientation (BNO085 rotation vector) available? It would remove the accelerometer-tilt limits (R-26). Owner: hardware teammate.
- Raw recording mode for data collection (USB serial or debug characteristic). Owner: hardware teammate.
- Bad-form recordings (swing, flare, half reps, incomplete extension, rushing, leaning) from several participants, with video, to set thresholds. Owner: team.
- Final fault list: back bending is now partly covered by the waist node (body lean). Confirm wording and thresholds with the PT advisor.
- Default target ROM and ROM threshold source for patients without an unaffected arm.
- Attention thresholds confirmed by a PT.
- Prescription defaults (sessions per week, reps per set, weights).
- LLM provider final confirmation (data terms, BAA availability, cost) and date of terms review.
- Firebase plan needed for MFA.
- Whether a web view of history/results for patients is needed.

## Appendix G: Hub-to-phone transport decision (Wi-Fi vs BLE)

**Trigger:** Team message to the advisor: (1) a phone joined to the device's Wi-Fi may lose internet access, so the patient app would not reach the backend or AI layer during a session; (2) the ESP32 supports only 2.4 GHz networks while the campus network uses 5 GHz; (3) Bluetooth raises phone-side module/handling and interference questions.

| Factor | Wi-Fi (device access point) | Wi-Fi (shared network) | BLE (proposed) |
|---|---|---|---|
| Phone internet during session | Often lost or unreliable; app cannot reach backend | Works if both on same network | Unaffected |
| Works with campus Wi-Fi | Not needed, but phone must leave campus Wi-Fi | Problematic: 2.4 GHz only, enterprise authentication and client isolation are common on campus networks | Not needed |
| Home use | Manual network switching needed | Needs home router credentials entered on the device (extra setup for older users) | Pair once, auto-reconnect |
| Setup friction | High (join network, local network permission) | High (provisioning credentials) | Medium (Bluetooth permission and one-time pairing) |
| Power | Higher | Higher | Lower |
| Throughput | High (not needed) | High (not needed) | Sufficient for rep-level events (a few hundred bytes per rep) |
| Radio coexistence on ESP32-C3 | Wi-Fi and BLE share one 2.4 GHz radio | Same | No Wi-Fi contention once Wi-Fi is removed |
| iOS app support | Supported | Supported | Supported via native BLE (requires development build) |
| Web fallback for patient view | Possible | Possible | Not for live capture on iPhone |

**Proposed approach:** BLE from hub to phone; the phone buffers sessions locally and uploads over its normal internet connection (cellular or home Wi-Fi) when available.

**What changes in the software because of this:**
- Patient app needs BLE handling, Bluetooth permission flow, pairing and reconnect UX
- Offline store-and-forward queue with idempotent ingestion
- No dependency on live internet during a session; AI tips appear when the upload and tip generation complete (rule-based tip shown immediately)
- iOS development build and physical-device testing for BLE; in-app simulator mode for everything else
- Device-to-patient binding and BLE pairing security

**What does not change:** backend, database, PT dashboard, scoring logic, and the de-identified AI layer.

**Interference note:** BLE uses adaptive frequency hopping in the crowded 2.4 GHz band. At the data rates here (rep-level events) interference should mostly appear as occasional latency; mitigations are buffering on the hub, sequence numbers, and auto-reconnect.