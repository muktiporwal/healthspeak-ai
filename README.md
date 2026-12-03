# HealthSpeak AI

A multilingual (English / Hindi / Urdu, with experimental Dogri) patient-intake and
clinic-queue **student prototype**. Patients describe a health concern by typing or
speaking; the server transcribes and translates locally, builds a **traceable,
rule-based** summary and a department suggestion, and staff review everything before
it is acted on.

> **Safety:** HealthSpeak AI is **not a medical device and is not clinically
> validated**. It does not diagnose, prescribe, or give medical advice, and it does
> not replace triage by qualified staff. Its emergency rules **miss many real
> phrasings** (see [Safety limitations](#safety-limitations)). Use only synthetic data.

## Status at a glance (3 December 2026)

| Label | Meaning |
|---|---|
| **Implemented** | The code exists |
| **Tested** | Covered by automated, browser or local-model tests with synthetic data |
| **Experimental** | Runs, but its output must not be relied on |
| **Partial** | Works in a limited way, or has not been verified |
| **Proposed** | An idea or plan; no code exists |

| Feature | Status |
|---|---|
| Accounts, consent, four roles, intake, staff review, queue, appointments, notifications, admin, kiosks | Implemented, tested |
| English / Hindi / Urdu interface (Urdu right-to-left) | Implemented, tested; Hindi/Urdu wording **not reviewed** by native speakers |
| Static emergency banner on screens | **Not included** (removed 3 December 2026); the "call 112" advice appears only in chat safety replies |
| Whisper speech-to-text | Implemented; tested on synthetic English audio only. Hindi, Urdu and Dogri speech **not measured** |
| IndicTrans2 translation to English | Implemented; tested on a few synthetic sentences. Quality **not reviewed** |
| Rule-based symptom extraction, negation and emergency rules | Implemented, tested; **partial** coverage, no clinical review |
| Department ML suggestion (TF-IDF + Logistic Regression) | Implemented, tested, **experimental** |
| Priority ML (TF-IDF + Logistic Regression) | Implemented, tested, **experimental, shadow only** |
| Dogri | **Experimental**, partial, hidden by default |
| SMS delivery | Partial: Twilio code never tested with a real message |
| Public deployment | Partial: demo path described, not verified |
| Clinician-labelled data, staff view of unsubmitted chats, live alerts, health-data encryption, a large language model | **Proposed / not implemented** |

## What "AI" means here

| Component | What it is | What it does | What it does not do |
|---|---|---|---|
| Whisper (`openai/whisper-medium`, pinned, local) | Pretrained neural speech-to-text | Produces a transcript the patient checks and edits | Advise or reply. Has no Dogri setting (Hindi is used) |
| IndicTrans2 (`ai4bharat/indictrans2-indic-en-dist-200M`, pinned, local) | Pretrained neural translation | Hindi, Urdu or Dogri **to English** | Advise or reply. Its output is not verified |
| TF-IDF + Logistic Regression (two scikit-learn models) | Small classifiers trained on **synthetic** data | Experimental advice to staff | Diagnose, or set the saved priority |
| Deterministic rules | Hand-written Python | Symptoms, negation, urgency, emergency guidance, department, follow-up questions | Understand wording nobody wrote a rule for |

**There is no generative large language model or chatbot in the application.** Chat
replies are fixed templates chosen by rules, and no patient audio or text is sent to a
cloud AI service. An AI coding assistant was used during development, including to
write the synthetic ML dataset.

Speech recognition uses **Whisper Medium**, meant to run on an NVIDIA GPU. Whisper Small
is a low-resource fallback that must be chosen explicitly (`start-demo.ps1 -Speech small`);
the application never switches model by itself.

### ML details

- **Department model (12 classes, confidence threshold 0.60):** only fills a gap when
  the rules matched nothing, recognised no health concern, or tied. It never replaces a
  department the rules matched. Staff confirm every department.
- **Priority model (routine / urgent, threshold 0.80):** **shadow only.** Its output is
  stored and shown to staff as not used. No code reads it to set, raise or lower the
  saved priority.
- Scores come from synthetic rows written by one author and are **not clinical
  accuracy**: see [MODEL_TEST_REPORT.md](MODEL_TEST_REPORT.md).
- Model files are not committed. Build them once, from `backend\`:
  `..\.venv\Scripts\python.exe -m app.ml.train`. Without them the rules work alone.

## Architecture

| Layer | Technology | Runs as |
|---|---|---|
| Frontend | React 18 + Vite, i18next (EN/HI/UR, Urdu RTL; Dogri behind `VITE_ENABLE_DOGRI=true`) | `npm.cmd run dev` → `http://localhost:5173` |
| Backend API | FastAPI, SQLAlchemy, Alembic | `uvicorn` → `http://127.0.0.1:8000` |
| Database | PostgreSQL 17 | Docker container via `compose.yaml` |
| Speech-to-text | Whisper (local, via `transformers`) | inside the backend process |
| Translation | IndicTrans2 (local, needs a Hugging Face login) | inside the backend process |
| ML advice | scikit-learn TF-IDF + Logistic Regression (local) | inside the backend process |

```text
healthspeak-ai/
├── src/                 # React app
│   ├── pages/           #   patient / staff / doctor / admin / auth screens
│   ├── services/        #   API client modules
│   ├── i18n/            #   en.json, hi.json, ur.json, doi.json
│   └── components/      
├── backend/             # FastAPI app — see backend/README.md
│   ├── app/             #   routers, services, schemas, database models, ai/ (rules, models), ml/
│   ├── alembic/         #   database migrations
│   └── tests/           #   pytest suite
├── e2e/                 # browser end-to-end tests (Edge/Chrome via CDP)
├── compose.yaml         # PostgreSQL
├── .env.example         # copy to .env
└── HealthSpeak_AI_CONTEXT.md   # project brief and phase plan
```

### What it does

- **Roles:** patient, doctor, staff, admin — enforced on the backend, not just hidden in the UI. Doctors read only the visits assigned to them; admins cannot read intakes.
- **Patients:** sign-up/login, profile, consent history, typed or spoken intake in their own language, up to 4 fixed follow-up questions, a preliminary department, visit status and queue token. **Staff see nothing until the patient submits.**
- **Speech and translation:** original words and English translation are stored separately; the patient approves or edits the transcript before sending it; raw audio is deleted after transcription by default.
- **Structured intake:** a rule-based extractor quotes the patient's own words (reported vs. denied symptoms, duration, severity, medicines, allergies, what was *not* mentioned) and suggests a department from configurable routing rules. Tied or empty matches are flagged for staff.
- **Safety rules:** red-flag symptoms and provisional self-harm, overdose/poisoning, stroke-like, severe-bleeding and other-person rules show emergency guidance in the chat and save the submitted intake as **Urgent**. The system only raises priority; staff change it with an audited reason.
- **Staff:** review, correct, confirm and route intakes; queue management; doctor schedules; appointments; in-app notifications.
- **Admin:** user management, departments and routing rules, kiosk registration, system health.
- **Hardening:** Argon2id passwords, expiring sessions, login lockout, rate limits, audit events, upload checks by file content, retention maintenance job.

## Quick start (Windows, PowerShell)

Setting up a new computer (including the model downloads and `start-demo.ps1`):
[LAPTOP_SETUP.md](LAPTOP_SETUP.md).

Prerequisites: **Node.js LTS**, **Python 3.12**, **Docker Desktop** (running), and
Git. Run everything from the repository root unless stated.

1. **Configure** — copy the example file and set your own passwords
   (`POSTGRES_PASSWORD`, the password inside `DATABASE_URL`, `SEED_DEMO_PASSWORD`):
   ```powershell
   Copy-Item .env.example .env
   ```
   `.env` is Git-ignored. Never commit it.

2. **Start PostgreSQL:**
   ```powershell
   docker compose up -d
   docker compose ps          # wait for "healthy"
   ```

3. **Install and prepare the backend:**
   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
   cd backend
   ..\.venv\Scripts\python.exe -m alembic upgrade head
   ..\.venv\Scripts\python.exe -m app.seed        # synthetic demo accounts
   ```

4. **Start the API** (still in `backend\`):
   ```powershell
   ..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
   ```
   Check <http://127.0.0.1:8000/api/health/db> and the API docs at <http://127.0.0.1:8000/docs>.

5. **Start the frontend** (new terminal, repository root):
   ```powershell
   npm.cmd install
   npm.cmd run dev
   ```
   Open <http://localhost:5173>.

Demo accounts (synthetic, password = your `SEED_DEMO_PASSWORD`):

| Role | Email |
|---|---|
| patient | `patient@example.com` |
| doctor | `doctor@example.com` |
| staff | `staff@example.com` |
| admin | `admin@example.com` |

### Optional: local speech and translation models

Speech recognition and translation are optional; without them the app still works
with typed intake and reports each model as *unavailable* at `GET /api/ai/status`.

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-ai.txt
```

Then follow **Local voice and translation** in [backend/README.md](backend/README.md)
for model download, the Hugging Face login the translation model needs, and the
optional GPU (CUDA) setup. Voice also needs **ffmpeg** installed and on your PATH (`ffmpeg -version`).

## Testing

| What | Command | Needs |
|---|---|---|
| Backend unit + API + migration + security tests | `cd backend; ..\.venv\Scripts\python.exe -m pytest -v` | PostgreSQL running |
| Same, plus real local models | set `$env:HEALTHSPEAK_AI_TESTS="1"` first | Downloaded Whisper and IndicTrans2 |
| Frontend production build | `npm.cmd run build` | Node |
| Browser end-to-end | `node e2e/run-all.mjs` | DB, API, frontend running, demo data, Edge or Chrome |

Tests use synthetic data. `pytest` uses a separate `healthspeak_test` database; the
browser tests **write synthetic records to the database the API is using**, so do not
run them against data you care about. A passing frontend build says nothing about the
backend — run the other two as well.

### Latest recorded results (3 December 2026)

| Run | Result |
|---|---|
| Backend, normal | 1,236 passed, 0 failed, 10 skipped |
| Backend, ML forced on (ML test file excluded; run before the Medium change) | 1,179 passed, 0 failed, 10 skipped |
| Speech, Dogri and language-pipeline files with real models enabled (re-run with Whisper Medium) | 87 passed, 0 failed (most of these still use stand-ins) |
| Browser, 16 suites on a throwaway database | 294 of 294 checks passed |
| Fresh emergency sentences | **11 of 20 correct** |

Browser suite 15 was not run (it needs the original database container), and
`run-all.mjs` was not run as one command. Passing tests show that the tested examples
behave as written, nothing more. Details: [MODEL_TEST_REPORT.md](MODEL_TEST_REPORT.md).

## Safety limitations

- **Emergency detection misses real emergencies.** On the latest freshly written
  sentences the rules were right on 11 of 20: 6 of 12 emergencies were missed and 3 of
  8 harmless sentences were flagged. Examples missed: "Dad is talking gibberish all of a
  sudden.", "My brother's leg is gushing blood." The sentences were written by the same
  author as the rules, so this is **not independent validation**.
- **No rule match does not mean "safe".** A real emergency can be saved as Normal.
- **Nobody is alerted.** The app does not call anyone, alert staff in real time, or show
  staff a chat that has not been submitted.
- There is **no always-visible emergency notice**; "call 112" appears only when the rules recognise a message.
- Safety rules and wording have had **no clinical review**. Hindi, Urdu and Dogri
  safety wording has had no fluent-speaker review
  ([backend/TRANSLATION_REVIEW.md](backend/TRANSLATION_REVIEW.md)).
- No testing with real patients, clinicians, recordings or phones.

## Documentation

- [MENTOR_TECHNICAL_REVIEW.md](MENTOR_TECHNICAL_REVIEW.md) — full technical review: architecture, safety, ML, testing, risks, proposals.
- [MODEL_TEST_REPORT.md](MODEL_TEST_REPORT.md) — model and test results with their limits.
- [backend/README.md](backend/README.md) — setup details, full API list by phase, AI models, queue/appointments, i18n/kiosks, troubleshooting, adding migrations.
- [HealthSpeak_AI_CONTEXT.md](HealthSpeak_AI_CONTEXT.md) — project brief, safety rules, phase plan.
- Interactive API reference: `/docs` on the running backend.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `/api/health/db` returns 503 | PostgreSQL isn't running: `docker compose up -d`. |
| `password authentication failed` | Password in `DATABASE_URL` differs from `POSTGRES_PASSWORD`. Postgres only reads `POSTGRES_PASSWORD` when the volume is first created. |
| Commands hang connecting to the DB | Use `127.0.0.1`, not `localhost`, in `DATABASE_URL` (Windows tries IPv6 first). |
| Port 5432 / 8000 / 5173 in use | Change `POSTGRES_PORT` and `DATABASE_URL`, or pass another `--port`. |
| Frontend can't reach the API | Check `CORS_ORIGINS` and `VITE_API_BASE_URL` in `.env`, then restart both servers. |
| Voice or translation says *unavailable* | See `GET /api/ai/status` (staff/admin) for the reason; install `requirements-ai.txt` and download the models. |

Never run `docker compose down -v` casually — it deletes the database volume.

## Known limitations

See also [Safety limitations](#safety-limitations).

- **Translation quality is not verified.** The real IndicTrans2 model has been run on a few synthetic sentences; no fluent speaker has reviewed its output. It can lose negation, numbers or who is affected.
- **Hindi and Urdu speech recognition is untested.** Only synthetic English audio has been used. Whisper quality on Hindi/Urdu speech, accents and noisy clinics is unknown.
- **The symptom lexicon and department routing rules are DRAFT** and need clinical review. The "attention" flags are a visibility aid, not triage.
- **Hindi and Urdu UI strings need native-speaker review.** Dogri has no reviewed wording.
- **ML models are experimental:** small synthetic dataset, one author, clear overfitting.
- **Consent wording is a draft** awaiting legal, privacy and clinical approval.
- **Stored health data is not encrypted by the application**, and the system is not end-to-end encrypted.
- **Not a medical device.** No diagnosis or prescribing. The emergency guidance is provisional. Do not use for real patient care.
- **Single-machine setup.** A clean install on a second machine has not been verified.
- **Notifications are in-app only.** No SMS/email/WhatsApp notification delivery is connected.
- Whisper Medium needs an NVIDIA GPU for a responsive demo: a 6 s clip took about 0.7 s on an RTX 3070 and about 15 s on the same PC's CPU.

## Proposed next steps (not implemented)

A hospital definition of "urgent" and clinician review of the rules; independent test
sentences; fluent-speaker review; consented, clinician-labelled data with ethics
approval; consented speech testing; encryption, retention and security review before
any deployment.

## Deployment requirements (before any real use)

- HTTPS in front of the API and frontend; set `APP_ENV=production`; restrict `CORS_ORIGINS` to the real frontend origin.
- Strong, unique secrets; secret storage outside the repository; no demo accounts (do not run `app.seed`).
- A managed, backed-up, access-controlled PostgreSQL (not the development container), with encryption at rest.
- A documented consent, retention and deletion policy, and a scheduled run of the maintenance commands (`python -m app.maintenance purge-sessions|purge-audio|status`, run from `backend\`).
- Legal and privacy review for the jurisdiction (health data), clinical sign-off on the lexicon and routing rules, and a security review/penetration test.
- Audio storage outside synced folders (default `%LOCALAPPDATA%\HealthSpeakAI\audio`), and `AUDIO_KEEP_AFTER_PROCESSING=false` unless policy says otherwise.
- Monitoring and log handling that keeps patient text out of logs.
