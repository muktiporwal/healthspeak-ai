# HealthSpeak AI — Backend

FastAPI + PostgreSQL backend for HealthSpeak AI.

| Phase | Status |
|---|---|
| 1 — Skeleton, database, health checks | done |
| 2 — Users, login/logout, roles, UI-language preference | done |
| 3 — Patient profiles, consent history; React login + sign-up connected | done |
| 4 — Conversations, intake submission, staff review/correction/confirmation | done |
| 5 — Local speech recognition (working) and translation (code ready, model needs your HF login) | partly |
| 6 — Structured intake, traceable summary, configurable department suggestion | done |
| 7 — Queue tokens, doctor schedules, appointments, notifications, dashboards | done |
| 8 — English/Hindi/Urdu UI, Urdu RTL, kiosks + system health, accessibility | done (translations need native review) |

## What runs where

| Piece | How it runs | Address |
|---|---|---|
| PostgreSQL 17 | Docker container `healthspeak-db` | `127.0.0.1:5432` |
| FastAPI API | Python on your machine (`.venv`) | `http://127.0.0.1:8000` |
| React frontend | `npm.cmd run dev` (unchanged) | `http://localhost:5173` |

## Folder layout

```
backend/
├── app/
│   ├── main.py              # creates the FastAPI app, CORS, registers routers
│   ├── seed.py              # creates synthetic demo users
│   ├── core/
│   │   ├── config.py        # settings read from the repo-root .env file
│   │   ├── enums.py         # Role, UiLanguage
│   │   ├── security.py      # Argon2id hashing, session tokens, phone/email normalising
│   │   └── permissions.py   # get_current_user (401) and require_roles (403)
│   ├── database/
│   │   ├── base.py          # SQLAlchemy Base that every model inherits from
│   │   ├── session.py       # engine + get_db() per-request session
│   │   └── models/          # users, auth_sessions, audit_events
│   ├── schemas/             # request/response shapes (validation)
│   ├── services/            # business logic (auth, users, audit)
│   └── routers/             # health, auth, users, admin_users
├── alembic/                 # database migrations (versions/ holds each change)
├── alembic.ini
├── tests/test_health.py
├── pytest.ini
└── requirements.txt
```

## First-time setup

Use **PowerShell**, starting in the repository root
(`...\HealthSpeakAI\healthspeak-ai`). Docker Desktop must be running.

1. **Create your `.env`** (skip if it already exists):
   ```powershell
   Copy-Item .env.example .env
   ```
   Open `.env` and change `change-me-local-dev-password` to your own password
   **in both places** (`POSTGRES_PASSWORD` and inside `DATABASE_URL`).
   `.env` is ignored by Git — never commit it.

2. **Start PostgreSQL:**
   ```powershell
   docker compose up -d
   docker compose ps
   ```
   Success: `healthspeak-db` shows `Up ... (healthy)`. The first run downloads
   the `postgres:17` image, which takes a minute.

3. **Install the Python packages** into the project's virtual environment:
   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
   ```
   (If `.venv` doesn't exist yet: `py -3.12 -m venv .venv` first.)

4. **Apply database migrations:**
   ```powershell
   cd backend
   ..\.venv\Scripts\python.exe -m alembic upgrade head
   ..\.venv\Scripts\python.exe -m alembic current
   ```
   Success: the last line shows the newest revision followed by `(head)`.

5. **Create the synthetic demo accounts** (still in `backend\`):
   ```powershell
   ..\.venv\Scripts\python.exe -m app.seed
   ```
   This uses `SEED_DEMO_PASSWORD` from `.env` for all four accounts:

   | Role | Email | Phone |
   |---|---|---|
   | patient | `patient@example.com` | `9000000001` |
   | doctor | `doctor@example.com` | `9000000002` |
   | staff | `staff@example.com` | `9000000003` |
   | admin | `admin@example.com` | `9000000004` |

   These are made-up accounts for local development only. Running the command
   again does nothing to accounts that already exist.

## Everyday commands (run from `backend\`)

```powershell
# Start the API (auto-reloads when you edit code). Stop it with Ctrl+C.
..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000

# Run the tests
..\.venv\Scripts\python.exe -m pytest -v
```

With the API running, open in a browser:

- <http://127.0.0.1:8000/api/health> → `{"status":"ok","database":"connected",...}` (503 and
  `"degraded"` if the database cannot be reached)
- <http://127.0.0.1:8000/api/health/db> → `{"status":"ok","database":"connected"}`
- <http://127.0.0.1:8000/docs> → interactive API documentation

## Trying login in the browser (`/docs`)

1. Open <http://127.0.0.1:8000/docs>.
2. `POST /api/auth/login` → **Try it out** → body
   `{"identifier": "admin@example.com", "password": "<SEED_DEMO_PASSWORD>"}` → **Execute**.
3. Copy `access_token` from the response, click **Authorize** (top right), paste it, **Authorize**.
4. Now `GET /api/users/me` and `GET /api/admin/users` work. Log in as the patient
   instead and `GET /api/admin/users` returns **403 Not permitted**.

## API so far

| Method & path | Who | Purpose |
|---|---|---|
| `GET /api/health`, `/api/health/db`, `/api/health/live` | anyone | usable (needs database) / database / process only |
| `POST /api/auth/login` | anyone | `{identifier, password}` (email or phone) → token |
| `POST /api/auth/logout` | logged in | Revokes the current token |
| `GET /api/users/me` | logged in | Own profile |
| `PATCH /api/users/me/preferences` | logged in | `{ui_language: "en" \| "hi" \| "ur"}` for this user only |
| `GET /api/admin/users` | admin | List users (`?role=doctor&limit=50&offset=0`) |
| `POST /api/admin/users` | admin | Create an account |
| `GET /api/consent/current?language=hi` | anyone | Current consent wording + version (en/hi/ur) |
| `POST /api/patients/register` | anyone | Patient sign-up: account + profile + consent in one step, returns a token |
| `GET/PATCH /api/patients/me` | patient | Own profile |
| `GET/POST /api/patients/me/consents` | patient | Own consent history / grant or withdraw |
| `POST /api/patients` | staff | Register a walk-in patient (no login account) |
| `GET /api/patients?q=` | staff | Search by name or phone |
| `GET/PATCH /api/patients/{id}` | staff | View (audited) / correct a patient |
| `GET/POST /api/patients/{id}/consents` | staff | Consent history / record consent on the patient's behalf |

| `POST /api/conversations` | patient | Resume the open conversation or start one (needs valid consent) |
| `GET /api/conversations/{id}` | owner patient | Conversation with messages |
| `POST /api/conversations/{id}/messages` | owner patient | `{content, language, input_mode}` → stored message + fixed acknowledgement |
| `POST /api/conversations/{id}/submit` | owner patient | Creates the intake (awaiting staff review) |
| `GET /api/patients/me/intakes` | patient | Own submissions and their review status |
| `GET /api/intakes?review_status=pending_review` | staff | Review list, oldest first |
| `GET /api/intakes/{id}` | staff | Full intake incl. messages and change history (audited) |
| `PATCH /api/intakes/{id}` | staff | `{final_text, reason}` — staff-reviewed English text |
| `POST /api/intakes/{id}/confirm` | staff | Confirm (optionally with a last edit) |

**Intake text rules:** `original_text` is exactly what the patient typed or
approved and is never changed. `english_text` is a copy when the patient used
English; for Hindi/Urdu it stays empty with `translation_status = pending` until
the local translation phase. `final_text` is the staff-reviewed version — every
change keeps the old and new value in `intake_revisions`. An intake cannot be
confirmed without English text. The chat assistant only sends a fixed
acknowledgement; it never interprets, diagnoses or advises.

**Consent:** the wording lives in `app/core/consent.py` and is a **draft that
must be reviewed by the hospital's legal, privacy and clinical teams**. Each
consent record stores the version the patient saw; consent history is
append-only (withdrawal adds a new row). Changing the wording means bumping
`CONSENT_VERSION`.

**Who sees patient records (for now):** front-desk staff only. Doctors will get
access to patients assigned to them once intake and queue features exist;
administrators manage accounts, not clinical records.

How login works: the server returns a random token valid for
`SESSION_TTL_MINUTES` (8 hours by default). Send it as
`Authorization: Bearer <token>`. The database stores only a SHA-256 hash of it,
so logout and deactivating a user take effect immediately. After 10 wrong
passwords an account is locked for 15 minutes (one address is refused after 5;
see **Rate limits and lockout**). Every failure returns the same
`401 Invalid credentials` so nobody can probe which accounts exist. Logins,
logouts, failed attempts, preference changes and account creation are written
to the `audit_events` table (never passwords or tokens).

## Local voice and translation (Phase 5)

Everything runs on this computer. The browser records audio and uploads it to
**this** API; nothing is sent to an outside AI service. (The earlier prototype
used the browser's built-in speech recognition, which sends audio to Google or
Microsoft servers — it has been removed.)

**1. Install the AI packages** (from `backend\`). With an NVIDIA GPU (recommended; several GB):

```powershell
..\.venv\Scripts\python.exe -m pip install -r requirements-ai.txt
..\.venv\Scripts\python.exe -m pip install --force-reinstall --no-deps torch==2.15.0 --index-url https://download.pytorch.org/whl/cu132
```

Without an NVIDIA GPU (CPU build; Medium is then slow):

```powershell
..\.venv\Scripts\python.exe -m pip install -r requirements-ai.txt --extra-index-url https://download.pytorch.org/whl/cpu
```

ffmpeg must be installed and on PATH (`ffmpeg -version`).

**2. Download the speech model** (Whisper Medium, ~3 GB, once per computer):

```powershell
..\.venv\Scripts\python.exe -m app.ai.download_models
```

Models go to the Hugging Face cache (`%USERPROFILE%\.cache\huggingface`), which
is outside this project, so they are never committed or synced by OneDrive.

**3. Translation model (needs your action).** The IndicTrans2 models are
*gated* on Hugging Face:

1. Create a free account at <https://huggingface.co>, open
   <https://huggingface.co/ai4bharat/indictrans2-indic-en-dist-200M> and accept
   the terms (do the same for the `-1B` model if you want the larger one).
2. Create an access token (Settings → Access Tokens, "Read") and run
   `..\.venv\Scripts\huggingface-cli.exe login`.
3. `..\.venv\Scripts\python.exe -m app.ai.download_models --translation-only`

Until then, Hindi/Urdu intakes are saved with *Translation pending*, the review
screen shows why, and staff can type the English version (or press
**Retry machine translation** after the model is installed).

| Setting | Default | Notes |
|---|---|---|
| Speech model | `openai/whisper-medium` (Apache-2.0, 2.9 GB) | Revision pinned. `openai/whisper-small` only if you set it yourself |
| Translation model | `ai4bharat/indictrans2-indic-en-dist-200M` (MIT, 0.91 GB) | `...-indic-en-1B` (4.1 GB) is more accurate; set `TRANSLATION_MODEL_ID`/`_REVISION` |
| Device | `auto` (GPU if a CUDA PyTorch is installed) | `cuda` without a usable GPU is reported as an error |
| Audio | max 10 MB / 120 s; webm, ogg, wav, mp3, m4a | Type checked by content, not file name |
| Raw audio | deleted right after transcription | Stored meanwhile in `%LOCALAPPDATA%\HealthSpeakAI\audio` |

**What is stored:** the raw machine transcript (`audio_transcriptions`), the
text the patient approved/edited (the message), and model id/revision, duration,
processing time and a SHA-256 of the audio — but not the audio itself.

**Status:** staff/admin can call `GET /api/ai/status` (add `?load=true` to load
models now) to see each model's name, revision, device and state, and whether
PyTorch can use the GPU. The server also prints the speech model, revision and
device when it starts. `python -m app.ai.preflight --load` checks the same
without the server. Every transcription record stores `model_id`,
`model_revision`, `device` and `processing_ms`, and the transcription API returns them.

**Measured on this development PC** (3 December 2026, one 6.3 s synthetic
English clip): Medium on the RTX 3070 about 0.7 s (about 2.5 GB GPU memory with
translation loaded); Medium on the CPU about 15 s. Fuller results, including
medicine names, numbers, negation and noise, are in `docs/evaluation/`.

**Not yet verified (be careful):**
- Hindi and Urdu *speech* recognition quality — no Hindi/Urdu speech samples were
  available (only English voices are installed for synthetic audio). Test with
  synthetic or consented, non-identifying Hindi/Urdu recordings before relying on it.
- Translation quality. The real `indictrans2-indic-en-dist-200M` model has been
  run locally, but only on a few synthetic sentences (results recorded
  3 December 2026): the Hindi and Urdu cases of the language pipeline test
  (16 sentences each, which check the Urgent/Normal outcome, not the wording of
  the translation), five Dogri sentences checked for key words, and browser suite
  11 (12 of 12 checks). The sentences were written for this project and have not
  been reviewed by fluent speakers. This does not show that translations are
  correct. Check medical vocabulary and Hindi/Urdu–English code-switching.

**GPU:** the development PC has an NVIDIA RTX 3070 (8 GB) and uses PyTorch
2.15.0 built for CUDA 13.2 (`+cu132`). Other cards or drivers may need a
different build: see <https://pytorch.org>.

## Structured intake and department suggestion (Phase 6)

When an intake has English text (typed in English, or after translation), the
server runs a **transparent rule-based analysis** — no generative AI model:

- `app/ai/lexicon.py` — approved symptom vocabulary (DRAFT, needs clinical
  review). Only phrases that literally appear are extracted; each item keeps the
  exact source words and their position.
- `app/ai/text_processing.py` — reported vs. **denied** symptoms ("no fever"),
  time and severity words, uncertainty, medicine/allergy sentences (verbatim),
  and a list of what was **not mentioned**. The summary quotes every item and
  says "Not a diagnosis. Requires staff review."
- `app/ai/department_classification.py` — scores departments with routing rules
  from the database. Ties are reported as *ambiguous* (staff must choose); no
  match falls back to the default department, labelled as such. "Attention"
  rules raise a visible flag for words hospital policy marks for prompt staff
  attention (e.g. "chest pain") — a flag, not a triage decision.
- Each run is stored in `intake_analyses` with the source text hash, engine,
  vocabulary and ruleset versions (append-only).

Staff must **choose the department when confirming** (the suggestion is only
pre-selected). Patients only ever see the department staff confirmed.

Default departments/rules (`app/core/default_routing.py`, DRAFT) are created by
`python -m app.seed`. Administrators can change them without code:

| Method & path | Who | Purpose |
|---|---|---|
| `GET /api/departments` | staff, doctor, admin | Active departments |
| `GET/POST /api/admin/departments`, `PATCH /api/admin/departments/{id}` | admin | Manage departments (only one default) |
| `GET/POST /api/admin/routing-rules`, `PATCH /api/admin/routing-rules/{id}` | admin | Manage rules (`route`: phrase → department, weight 1–10; `attention`: flag phrase) |
| `POST /api/intakes/{id}/analyse` | staff | Re-run analysis (`{"source": "final_text"}` uses the staff-reviewed text) |
| `POST /api/intakes/{id}/confirm` | staff | Now requires `department_id` |

## Context-aware extraction, symptom review and returning-patient history

**Extraction (`rules-v2`)** still only reports what the patient literally said, but
every symptom mention now carries a status:

| Status | Example | Counts for routing? |
|---|---|---|
| `current` | "I have a cough" | yes |
| `uncertain` | "I think I might have a fever" | yes, flagged for review |
| `negated` | "I do not have fever" | no |
| `historical` | "I had fever last week" | no |
| `third_party` | "my mother has a headache" | no |

Severity, duration, frequency, timing and triggers are attached to a symptom
only when stated in the **same clause** (marked `shared` when the clause names
several symptoms). One-typo spellings ("vomitting") are matched conservatively
(6+ letters, same first letter, never when two symptoms are equally close, with
an ordinary-word stoplist) and flagged for review. Text that matched nothing is
kept verbatim in `extraction.unmatched`. Symptom ids are internal (`hs.fever`);
`external_codes` is empty on purpose: SNOMED/ICD mapping needs a clinical
terminologist and must not be guessed.

**Department suggestion** ignores negated / past / other-person phrases (listed
under `suggestion.excluded`), can return `out_of_scope` or `ambiguous`, lists
`review_reasons`, and **never reports a confidence number** (rule weights are not
probabilities). It is never final: staff choose the department. An experimental
model can fill gaps the rules leave (next section); no reviewed, labelled dataset
exists.
Urgent escalation stays with the hospital's own workflow; "attention" phrases are
only a visible flag.

**Translation safety.** Machine-translated English is always flagged for review,
and `app/ai/translation_checks.py` warns when a negation word or a number in the
Hindi/Urdu original has no counterpart in the English. The original text is
never overwritten.

**Persistence (migration `0009`, additive only).** `extracted_symptoms` stores
the AI reading (immutable) beside the staff decision (`review_status`,
`confirmed_term`, `confirmed_status`, reviewer, time, note). Each staff change is
also appended to `intake_revisions` (`field = 'symptom'`) and the audit log.
Reviews carry over when an intake is re-analysed. Analyses made before the
migration keep their JSON; "Re-create summary" creates the rows.

**Returning patients.** Each submission is its own intake (encounter) tied to the
patient *record id* of the logged-in account — never matched by name or phone.
History is assembled when read, so earlier encounters are never copied into or
changed by new ones.

| Method & path | Who | Purpose |
|---|---|---|
| `GET /api/intakes/{id}/history?limit&offset` | staff | Earlier encounters of the same patient (before this intake) + recurring symptoms; audited |
| `GET /api/patients/{id}/history?limit&offset` | staff | All encounters of one patient; audited |
| `GET /api/patients/me/history?limit&offset` | patient | Own visits, staff-confirmed information only (no AI output) |
| `POST /api/intakes/{id}/symptoms/{symptom_id}/review` | staff | `confirm` / `reject` / `correct` one symptom |
| `POST /api/intakes/{id}/symptoms` | staff | Add a symptom the system missed |

Limits: `limit` 1–50. Symptom changes are refused (409) once an intake is
confirmed. Doctors and admins have no history access yet (doctor access should
follow the queue-assignment rules).

## Experimental triage models (TF-IDF + Logistic Regression)

Two scikit-learn models in `app/ml`: **department** (the 12 existing codes) and
**priority** (routine / urgent). **Trained on synthetic data written for this
project. Not clinically validated.** See `app/ml/data/README.md`.

```powershell
python -m app.ml.train     # writes app/ml/artifacts (not in git); restart the API afterwards
```

* Runs when an intake is analysed, on the English text, offline. The result is
  stored in `suggestion.ml` and shown to staff; patients do not see it.
* Department: used only if the rules matched nothing or tied, and the model is
  above its confidence threshold. It never replaces a rule match.
* Priority: **experimental, shadow only. It never determines or changes the saved
  priority**; it is stored and shown to staff as unused.
  Emergency rules override it; low confidence, unfamiliar words, uncertain
  evidence or failure give "staff review needed".
* No trained files, `ML_ENABLED=false`, a damaged file or another scikit-learn
  version: the application uses the rules as before. State: `GET /api/ai/status`.
* `app/ml/artifacts/evaluation.json` holds the metrics of the last training run.
* Model files are pickles: protect that folder like source code.
* **Both models are experimental.** Emergency rules override them. Only
  clinician-labelled data and an appropriate clinical review could support any
  future clinical use.

## Provisional self-harm, overdose and other-person emergency rule

`app/ai/risk_rules.py` raises priority to Urgent for current, unclear or
suspected self-harm and overdose statements. It is a **provisional engineering
safeguard, not a hospital policy or a clinical assessment**. Its wording lists,
including the Hindi, Urdu and Dogri ones, are unreviewed and will miss indirect
statements. It also raises Urgent when someone else (child, parent, friend...)
appears to have an emergency now, and says who; past events and family history are
only noted. Other languages reach the English patterns through translation. **Hospital and clinical review is required before real use.**

Stroke-like signs (face drooping or crooked, sudden unclear or jumbled speech) and
severe bleeding are covered for anyone, including when who is affected is not
stated; the chat then does not claim that the patient is the affected person. On
unseen wording these rules have caught well under all of it each time they were
checked (7 of 17, later 11 of 20, same author), so treat silence from them as
meaning nothing. Hindi/Urdu wording awaiting review: `TRANSLATION_REVIEW.md`. **Not clinically validated.**

The screens have no always-visible emergency banner; "call 112" is given only in chat safety replies,
so a message the rules miss gets no emergency advice.

## Queue, appointments, notifications, dashboards (Phase 7)

- **Queue (D5):** confirming an intake puts the patient in that department's
  queue *in the same database transaction*. Tokens count per department per
  hospital-local day (`ORT-001`, `GM-002`; an atomic counter makes concurrent
  requests safe). One active visit per patient per day. Status flow:
  `waiting → checked_in → in_consultation → completed` (or `cancelled` /
  `no_show` before consultation). Staff may make every allowed change; doctors
  may only call in and complete patients **assigned to them**, and cannot see
  anyone else's visits (404).
- **Schedules & appointments (D6):** weekly doctor schedules in local time
  (`HOSPITAL_TIMEZONE`, default `Asia/Kolkata`; stored as UTC). Free slots are
  computed from schedules minus booked appointments; the database refuses two
  booked appointments for one doctor at the same start time. Doctors can mark
  their own appointments completed / no-show, not cancel them.
- **Notifications:** short in-app messages (no clinical details) for: visit
  token, intake reviewed, "it's your turn", appointment booked/cancelled,
  doctor assigned.
- **Dashboards:** staff (today's queue, intakes awaiting review, attention
  flags, appointments, average wait), doctor (own counts), admin (totals by
  role/status/language/department, transcription and translation results, AI
  model state). Dashboards contain counts only — no names or identifiers.
- `python -m app.seed` also gives the demo doctor a synthetic schedule
  (Mon–Sat 09:00–13:00, General Medicine, Room 101).

| Method & path | Who | Purpose |
|---|---|---|
| `POST /api/queue` | staff | Add a patient to today's queue (`patient_id`, `department_id`, optional doctor) |
| `GET /api/queue?status=&q=&day=` | staff (all) / doctor (own) | Today's queue with tokens and position |
| `GET /api/queue/{id}` | staff / assigned doctor | Visit details, confirmed intake, notes (audited) |
| `POST /api/queue/{id}/status` | staff / assigned doctor | Change status (rules above) |
| `PATCH /api/queue/{id}` | staff | Assign/unassign doctor, move department (new token) |
| `POST /api/queue/{id}/notes` | staff / assigned doctor | Care-team note |
| `GET /api/patients/me/visits` | patient | Own token, status, people ahead |
| `GET /api/doctors` | staff, doctor, admin | Doctors and their departments |
| `GET/POST /api/doctor-schedules`, `PATCH .../{id}` | staff, admin (doctors read own) | Weekly schedules |
| `GET /api/appointments/slots?doctor_user_id=&day=` | staff | Free slots |
| `POST /api/appointments` | staff | Book (`starts_at` must include a time-zone offset) |
| `GET /api/appointments?day=` | staff / doctor (own) | Appointments for a day |
| `POST /api/appointments/{id}/status` | staff / own doctor | completed, cancelled, no_show |
| `GET /api/patients/me/appointments` | patient | Own appointments |
| `GET /api/notifications`, `POST .../{id}/read`, `POST .../read-all` | any logged-in user | Own messages |
| `GET /api/dashboard/staff` / `doctor` / `admin` | that role | Aggregated counts |

## Languages, Urdu RTL, kiosks, system health (Phase 8)

**Display languages (frontend, `src/i18n/`):** English, Hindi and Urdu with
react-i18next (`en.json`, `hi.json`, `ur.json` — same keys). Urdu switches the
whole page to right-to-left (`<html dir="rtl">`), mirrors arrows and
direction-dependent spacing, and uses Noto Naskh Arabic; Hindi uses Noto Sans
Devanagari. **The Hindi and Urdu texts have not been reviewed by a native
speaker or clinician yet — please arrange that before real use.**

- Before login the device's language is used (remembered in this browser).
- After login each user's **own** `ui_language` is applied and changes are saved
  to *their* account only (`PATCH /api/users/me/preferences`). A patient picking
  Urdu never changes a doctor's or staff member's screen. Logging out returns to
  the device language.
- The display language is separate from the language a patient **speaks** in
  (chosen on the voice/chat screens).
- Patient-facing pages are fully translated; staff, doctor and admin screens have
  translated navigation, headings and lists, while detailed review panels and
  machine-generated summaries remain in English.
- Known server messages (wrong password, duplicate account, voice errors...)
  are shown translated; other server errors appear in English.

**Kiosks (D8):** an administrator registers a kiosk on the admin dashboard (or
`POST /api/admin/kiosks`) and receives a secret key **once**. Open
`http://<frontend>/?kiosk=<key>` once on the kiosk device: the key is stored on
that device, removed from the address bar, and the kiosk sends a heartbeat every
minute (`POST /api/kiosks/heartbeat`, header `X-Kiosk-Key`) with its microphone
permission state. On a kiosk, a logged-in person is **logged out automatically
after 2 minutes without activity** so the next person never sees their data.
Only the key's SHA-256 hash is stored; keys can be rotated and kiosks
deactivated.

**System health:** `GET /api/admin/system-health` (shown on the admin
dashboard): database, ffmpeg, audio storage (writable / free space), each AI
model's state and reason, failed transcriptions (24 h), pending/failed
translations, and kiosks online.

| Method & path | Who | Purpose |
|---|---|---|
| `POST /api/kiosks/heartbeat` | kiosk device (key) | Heartbeat |
| `GET/POST /api/admin/kiosks`, `PATCH .../{id}`, `POST .../{id}/rotate-key` | admin | Manage kiosks |
| `GET /api/admin/system-health` | admin | Service status |

**Accessibility:** visible keyboard focus, labelled icon-only buttons and form
fields, `aria-live` notifications, reduced-motion support, `lang`/`dir` set on
the page.

## Profile, past history and forgot-password (patients)

- **My Profile** (`GET/PATCH /api/patients/me`): a patient can change name, date of birth, gender and
  speaking language. Past visits are never copied from the profile, so editing it cannot change them.
- **Mobile number** (`POST /api/patients/me/phone/request` then `/confirm`): add, verify or change the
  number. The code goes to the NEW number; the current number keeps working (login, password reset)
  until the code is confirmed. A number already used by another account is refused (both when asking
  and when confirming). Numbers that existed before this feature show "Not verified" until confirmed.
  `phone_verified` is true only after an SMS code was entered.
- **Past History** (`GET /api/patients/me/history`): its own page, read-only. The dashboard's
  *View* button on a submitted concern opens this page with that visit highlighted.
- **Forgot password by SMS code** (`POST /api/auth/password-reset/request` then `/confirm`):
  patients only. 6-digit code, valid 10 minutes, stored only as a hash, locked after 5 wrong tries,
  one new code per minute and 5 per hour. The request step answers the same for every number. A
  successful reset signs the account out on all devices and clears any login lockout. Staff, doctor
  and admin passwords are still reset by an administrator.
- **Delivery is never faked.** If SMS cannot be delivered (provider not configured, or it refuses the
  message) the API answers `503` with a clear message and the screen shows it; a code that was not
  delivered is cancelled. `SMS_PROVIDER=console` (default) is a **development mode**: nothing is sent;
  the code is printed in the API window AND shown on screen in a banner that says so. That happens only
  when `APP_ENV=development` and `SMS_PROVIDER=console` (hide it with `DEV_OTP_ECHO=false`); in any other
  setup the code is never returned or logged, and the console provider is refused in production.
  `SMS_PROVIDER=twilio` sends a real SMS (needs `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`,
  `TWILIO_FROM_NUMBER`; the Twilio call itself has only been tested with a stand-in, not a real account).
  Sending phone numbers to an SMS provider is a privacy decision for the hospital to approve first.

## Chat assistant: follow-up questions and a preliminary department

Every patient message now gets a real reply (`app/ai/dialogue.py`, `app/services/dialogue_service.py`).
It is rule-based, not a generative model, and it never diagnoses, prescribes or reassures.

1. The message is understood: English as written; Hindi/Urdu are translated with the local model
   (`messages.english_text`, the original `content` is never changed), plus a native-script glossary as a
   safety net (`app/ai/dialogue_text.py`) so common symptoms and "not"/"नहीं"/"نہیں" still work if the
   model is missing.
2. The **whole conversation so far** is analysed (extractor + routing rules), so the last message alone
   never decides anything. Negated, past and other-person symptoms do not count. The selected language
   is never a feature.
3. It asks ONE useful missing question at a time (where is the pain, how long, how strong, other
   symptoms, medicines/allergies), never the same twice, at most `DIALOGUE_MAX_QUESTIONS` (4).
4. **Urgent symptoms** (chest pain, trouble breathing, fainting, or any hospital "attention" phrase) skip
   the questions and give emergency guidance with `EMERGENCY_NUMBER`. Lower-right abdominal pain with
   fever adds a "may need urgent evaluation" caution.
5. Then it explains the **preliminary** department in the patient's language, with a match strength
   (`clear` / `likely` / `unclear` - NOT a probability) and why. Equal scores say "staff will choose".
6. Each assistant message stores what it understood in `messages.meta`; the patient can review the whole
   chat and send; staff get the original messages, extracted symptoms and the saved suggestion.

A routing rule now also fires when the extractor found the same symptom in other words ("my stomach has
been hurting" matches the rule "stomach pain"), once per department and symptom. The Hindi/Urdu wording
is DRAFT and needs review by native speakers and clinicians.

## Dogri (`doi`, Devanagari)

Dogri is a patient language next to English, Hindi and Urdu. It goes through the SAME dialogue engine
(no separate Dogri bot). What is verified and what is not:

| Part | Status |
|---|---|
| Language value | ISO 639-3 `doi`. Accepted by the chat, voice, profile, registration and kiosk APIs and stored in all six language columns. Migration `0012` replaces their CHECK constraints (adds `doi`; no row is read or changed; downgrade is refused while any `doi` row exists). Apply with `python -m alembic upgrade head`. |
| Translation (Dogri -> English) | **Supported.** The installed IndicTrans2 `indic-en` model has `doi_Deva` in its vocabulary, and a real run translated test sentences correctly, including negation, durations and red-flag phrases (`HEALTHSPEAK_AI_TESTS=1`). Only a small set of sentences written for this project has been checked, not a clinical corpus. The original text is never overwritten; the English text is a separate, labelled machine translation. |
| Speech to text | **NOT supported by Whisper.** Whisper's tokenizer has no Dogri language token (checked). Dogri audio is decoded with the Hindi setting, closest Devanagari language it knows, and the API returns a `limitation` message that the app shows next to the transcript. The patient must check and correct it; the raw transcript is kept separately. No genuine Dogri recordings were available, so Dogri speech accuracy is **untested**. A purpose-built model (for example AI4Bharat IndicConformer, which lists Dogri) would be the proper fix; it was not installed (large download, licence and hardware review needed). |
| Chat wording | DRAFT Dogri templates, symptom and department names in `app/ai/dialogue_text.py`. Needs a fluent Dogri speaker and a clinician. |
| Symptom understanding | Translation first, then a Dogri glossary (`DOGRI_GLOSSARY`, Dogri postposition `च`, negation `नेईं`, `थमां` durations, `सज्जा`/`खब्बा` sides) as a safety net, so a missed word in translation does not hide a symptom. Extend the glossary with a fluent speaker; it is not a complete dictionary. |
| Romanised Dogri | Not converted. A hint asks the patient to type Devanagari or speak. Spellings are never changed automatically. |
| Consent text | No reviewed Dogri legal text exists, so Dogri readers are shown the Hindi consent text (marked draft). |

## Input guard, saved priority, field evidence, Dogri transcript suggestion

- **Input guard** (`app/ai/intent_guard.py`, used by `dialogue_service`): deterministic, no model. Unsafe
  requests (weapons/explosives/harming someone) get a brief refusal with no instructions; clearly unrelated
  questions (weather, jokes, sport, trivia) get a polite redirect (shorter on repeats); appointment/department/
  app-help questions get a short honest help text; greetings are welcomed. A message with ANY symptom or health
  word is never guarded, and emergencies always win. Guarded messages stay in the chat log but are flagged
  `skip_intake`, so they never become intake text, symptoms or a record (a chat with only off-topic messages
  cannot be submitted). Wording is in `dialogue_text.py` for en/hi/ur/doi (Urdu and Dogri are DRAFT).
  Limit: it recognises listed patterns only; unusual off-topic wording is treated as health (the safe default).
  The guard does not detect self-harm itself. That is done by the provisional deterministic rules in
  `app/ai/risk_rules.py` (see "Provisional self-harm, overdose and other-person emergency rule"), and the guard
  does not set aside a message in which they find a self-harm statement. Current, unclear or suspected statements
  raise priority to Urgent; clearly denied or past ones and topic mentions are noted for staff only. The rules are
  hand-written: they miss indirect or unlisted wording, can flag harmless text, their Hindi, Urdu and Dogri phrase
  lists do not interpret negation, and they are **not clinically validated**. No match does not mean no risk.
- **Priority** (`intake_records.priority`, migration `0013`): Urgent when the existing emergency rules fired
  (`app/ai/urgency.py`: red-flag symptoms or hospital attention rules) or the provisional risk rules did
  (`app/ai/risk_rules.py`), otherwise Normal. The system can only
  raise it; only staff can change it (`PATCH /api/intakes/{id}/priority`, reason required, kept as a revision and
  an audit event). The staff queue lists urgent first.
- **Field evidence** (`app/services/evidence.py`): no percentages. Each symptom/field is labelled Exact match,
  Possible match (spelling variant), Added or corrected by staff, or Not found, from metadata that was already
  stored (no migration). Staff additions/corrections are never shown as AI extraction.
- **Dogri transcript suggestion** (`app/ai/dogri_normalize.py`): a conservative respelling of a few Hindi
  function words (`में→च`, `है→ऐ`, `नहीं→नेईं`, `मुझे→मिगी`, `से→थमां` after time words, ...) in the Hindi-setting
  transcript. It is a display aid, not speech recognition: the raw transcript is stored unchanged, the app labels
  the text "suggested, not verified", the patient can switch back to the original and edit, and only what they
  send is used. Unknown words are left alone.

## Tests

`pytest` uses a separate database named `healthspeak_test` (created
automatically). Tables there are emptied before every test, so your development
data is never touched. The migration test briefly creates and deletes a scratch
database `healthspeak_migration_test`.

**Stand-in tests (the default).** Tests never load the real Whisper or
IndicTrans2 models unless you opt in: they are replaced with stand-ins (and "not
installed" behaviour is tested too). Passing these says nothing about how well
the real models recognise or translate speech.

**Real-model tests (opt in).** These need the downloaded models:

```powershell
$env:HEALTHSPEAK_AI_TESTS = "1"; ..\.venv\Scripts\python.exe -m pytest tests/test_speech.py tests/test_dogri.py tests/test_language_pipeline.py
```

Recorded 3 December 2026 with Whisper Medium: that command's three files had 87 passed, 0 failed,
but **only 10 of the 87 load a real model**; the rest do not.

| Real-model test | Cases | What it checks |
|---|---:|---|
| Whisper, synthetic English recording in `tests/fixtures/` | 1 | Three phrases appear in the transcript |
| IndicTrans2, Dogri | 5 | Key words appear in the English output |
| Language pipeline, English / Hindi / Urdu | 3 | Urgent/Normal outcome for 16 sentences per language |
| Language pipeline, Dogri | 1 | Outcome is printed; urgency is not asserted |

No Hindi, Urdu or Dogri speech is tested. The normal run recorded the same day:
1,236 passed, 0 failed, 10 skipped. More detail and limits:
[MODEL_TEST_REPORT.md](../MODEL_TEST_REPORT.md).

## Stopping the database

```powershell
docker compose down      # stops the container, KEEPS your data
```

**Do not** run `docker compose down -v` — the `-v` deletes the database volume
and all its data permanently.

## Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| `/api/health/db` returns 503 `Database unavailable` | PostgreSQL isn't running → `docker compose up -d`, then check `docker compose ps`. |
| `password authentication failed` | The password in `DATABASE_URL` doesn't match `POSTGRES_PASSWORD`. Note: PostgreSQL only reads `POSTGRES_PASSWORD` the *first* time the volume is created. |
| Commands hang when connecting | Make sure `DATABASE_URL` uses `127.0.0.1`, not `localhost` (on Windows, `localhost` tries IPv6 first and Docker only listens on IPv4). |
| Port 5432 or 8000 already in use | Change `POSTGRES_PORT` (and the port in `DATABASE_URL`) in `.env`, or run uvicorn with a different `--port`. |

## Adding database tables later (Phase 2+)

1. Create a model class inheriting from `app.database.base.Base`.
2. Import the model module in `alembic/env.py` (see the comment there).
3. `..\.venv\Scripts\python.exe -m alembic revision --autogenerate -m "add users"`
4. Review the generated file in `alembic/versions/`, then `alembic upgrade head`.

## Doctor verification, role dashboards, demo OTP (migration 0014)

**Environment fails closed.** `APP_ENV` defaults to `production`; only the exact value `development` enables demo
behaviour (on-screen reset code, `/docs`). Unset, `prod`, `staging` or a typo are all treated as production, and a
production start is refused unless: the database password is not the example and `SEED_DEMO_PASSWORD` is unset, `CORS_ORIGINS` are `https://`
addresses (no `*`, no localhost), `SMS_PROVIDER` is `console`/`twilio` (twilio needs all three `TWILIO_*` values),
`DEV_OTP_ECHO` is not on, and raw audio retention is off. The on-screen code additionally needs the console provider and
CORS origins that are all localhost, so a demo copy left on a public address never shows codes. Local demo: keep
`APP_ENV=development` in your `.env`.

**Rate limits and lockout (security phase 2).** Public endpoints are limited per client address (`app/core/ratelimit.py`):
login (30/min), patient sign-up (30/h), password-reset request (15/h) and confirm (30/h); over the limit the API answers
`429` with `Retry-After`, without touching the database or logging who it was. Failed logins are also counted per
address AND account: 5 wrong passwords from one address refuse that address for that account for 15 minutes (the account
itself is not locked), and the account lock needs 10 wrong passwords from any addresses, so one attacker can no longer lock
a doctor or administrator out, while guessing from many addresses still locks it. Limits are held in memory per server
process (N workers = up to N times the limit) and reset on restart. The address is what uvicorn reports: the connecting
socket, or the visitor's `X-Forwarded-For` address when the request comes through a proxy/tunnel on the same PC (uvicorn's
default; the demo's `cloudflared` works this way, and a forged header cannot win because uvicorn takes the rightmost entry
it does not trust). For a proxy on ANOTHER machine, or `--no-proxy-headers`, set `TRUSTED_PROXY_HOPS=1`; check with two
different visitors that they do not hit each other's limit.
Limits are shared by everyone behind one network address (for example a hospital's NAT), so someone on the same network could
make another person's login from that address fail for 15 minutes; tune the values for your site.

**There is no public doctor sign-up.** `POST /api/doctors/register` was removed (it let anyone flood the approval list or
claim a real doctor's registration number). An administrator creates doctor accounts with `POST /api/admin/users`
(role `doctor`); those have no `doctor_profiles` row and count as verified. A `doctor_profiles` row with status
**pending** (applications created before this change) still gets NO doctor access: `core/permissions.require_roles`
refuses EVERY doctor endpoint (403) until an administrator approves
(`POST /api/admin/doctors/{id}/approve`, or `/reject` with a required reason). Both decisions are audited
(`doctor.approved/rejected`). A doctor's own status is at `GET /api/doctors/me/verification` (the only
endpoint open to a pending doctor). Pending doctors also cannot be assigned patients or appear in doctor pickers.
Nobody can change their own role: preferences/profile/registration bodies reject a `role` field, and creating
other roles stays administrator-only. Approved doctors read (read-only) the intake, priority, symptoms, field evidence
and history of visits assigned to **them** (`GET /api/doctor/intakes/{id}` and `/history`; other doctors get 404).
Doctors created directly by an administrator (the seeded demo doctor) have no profile row and count as verified.

**Limits (say so):** the submitted details are claims; nothing checks a registration number against a real council
register, the administrator must do that. No email/phone verification for doctors, no document upload, no rate
limit on the public endpoint.

**Demo OTP.** In development (APP_ENV=development, console SMS provider, DEV_OTP_ECHO not false) the API returns
`dev_code` and the UI shows a "DEMO MODE" notification-style panel saying no real SMS was sent. In production the API
never returns the code, so the panel cannot appear. Twilio is implemented but has NOT been tested with a real SMS.

**Dogri** is hidden from every language picker (frontend flag in `src/i18n/languages.js`; set
`VITE_ENABLE_DOGRI=true` to show it for testing). Backend support, translations and DB values are unchanged. An
account whose saved display language is Dogri is shown English, labelled English.
