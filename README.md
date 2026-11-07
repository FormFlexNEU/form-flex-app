# FormFlex

Wearable-sensor feedback for at-home physical therapy (bicep curl). This repo is the software
side: patient iOS app, PT web dashboard, backend, and AI layer. Requirements live in
[SRS.md](SRS.md); the hub firmware hand-off (rep features, 38-byte BLE rep event, acceptance
tests) is [FIRMWARE_REP_FEATURES.md](FIRMWARE_REP_FEATURES.md). To see reps live while recording with the USB logger, follow
[TESTING_LIVE.md](TESTING_LIVE.md). Requirement IDs (e.g. `FR-B-12`, `DEID-08`) are referenced in code comments.

```
backend/             FastAPI + SQLAlchemy + Alembic (Python 3.11+, uv)
  app/scoring/       rule-based rep scoring, adherence, trend, attention flags (Appendix D)
  app/datasource/    MockSource / ReplaySource / LiveSource behind one interface (Section 5)
  app/ai/            LLMClient, allowlist payload builder, rule-based fallback, output guard
  app/routers/       REST API (Appendix B)
  tests/             scoring, metrics, API authz (AUTH-10), de-identification canaries (DEID-08)
apps/patient/        Expo (React Native) iOS app, in-app simulator + BLE adapter, offline queue
apps/dashboard/      Next.js PT dashboard
packages/design-tokens/  colors, spacing, type scale shared by both clients
```

## Quick start (no hardware needed)

```bash
# 1. Backend
cd backend
cp .env.example .env
uv sync
uv run python -m app.seed          # fictional PT + 5 patients, 6 weeks of mock sessions
uv run uvicorn app.main:app --reload
# API docs: http://localhost:8000/docs

# 2. PT dashboard (new terminal, from repo root)
npm install
cp apps/dashboard/.env.example apps/dashboard/.env.local
npm run dashboard                  # http://localhost:3000, signed in as dev:pt-demo

# 3. Patient app
cp apps/patient/.env.example apps/patient/.env
cd apps/patient
npx expo run:ios                   # builds a development build (Expo Go can't load BLE modules)
```

The patient app defaults to `EXPO_PUBLIC_DEVICE_MODE=simulator`, which emits mock rep events
through the same interface as the BLE adapter, so it runs on the iOS Simulator. Use `ble` on a
physical iPhone once the hub exists.

### Dev auth

With `AUTH_MODE=dev` the backend accepts `Authorization: Bearer dev:<auth_uid>` for seeded
users: `pt-demo`, `patient-demo`, `admin-demo`. It refuses dev auth on non-sqlite databases.
Set `AUTH_MODE=firebase` (and the Firebase env vars in each app) for real sign-in.

## Checks

```bash
cd backend && uv run pytest && uv run ruff check .
npm run typecheck && npm test      # from repo root
```

## How the pieces fit

- **Data contract:** the hub sends per-rep events (Appendix C). Both the phone and backend
  score them with the same rules; the backend copy is the source of truth and re-scores on
  upload. `apps/patient/src/scoring/scoringDefaults.json` must match
  `backend/app/scoring/scoring_defaults.json` (a backend test enforces it).
- **Offline:** sessions are saved to SQLite on the phone with a client UUID and uploaded when
  online. `POST /sessions` is idempotent on that UUID.
- **Thresholds:** defaults in JSON, overridable globally (admin) or per patient (PT) via
  `PATCH /thresholds`. No code changes needed to tune.
- **AI:** off by default (`AI_ENABLED=false`). Provider and model are config (`LLM_PROVIDER=openai`, `LLM_MODEL=gpt-5.4-mini`). Every session gets a rule-based tip right
  away; `POST /sessions/{id}/tip` upgrades it to an LLM tip when AI is on. Prompts are built
  only from `app/ai/payload.py` models (numbers and enums, no identifiers, no dates). Output
  that fails the guard falls back to the rule tip.
- **Privacy:** names and contact details live only in `patient_identity`; every other table
  uses a pseudonymous patient ID. Synthetic data only (SEC-03).

## Status against the SRS phases

| Phase | State |
|---|---|
| 0 Foundations | Monorepo, CI, schema + initial migration, API, design tokens, `LLMClient` |
| 1 Data + scoring | Mock and replay sources, scoring engine, metrics, seeded personas, tests |
| 2 Backend | Endpoints for both clients, dev/Firebase auth, RBAC, idempotent ingest, audit log on PT access |
| 3 Patient app | Setup, calibration, live session, results, history, offline queue, sync (simulator mode) |
| 4 PT dashboard | Roster with flags/sort/filter, patient detail, add patient, notes, weekly summary |
| 5 AI layer | Rule fallback, allowlist payloads, guard, canary tests, OpenAI client (`gpt-5.4-mini`, default) and Anthropic client behind `LLMClient` (needs API key + terms review, DEID-07) |
| 6 Hardware | First real recordings (P01) in `backend/fixtures/real/`; reference feature extractor (`imu_csv.py`) and 38-byte rep-event format specified for firmware; `BleLink` decodes it, GATT UUIDs still placeholders |
| 8 Security hardening | Not started: invites (`/pt/invites` returns 501), MFA, Keychain tokens, timeouts, rate limits |
| 9 Stretch | Not started |

Open items needing other people: GATT UUIDs and rep-event byte layout (hardware), final fault
list and attention thresholds (PT advisor), LLM provider data terms (DEID-07).
