# HealthSpeak AI: Technical Review

**Prepared for:** mentor technical review
**State described:** 3 December 2026, branch `presentation/healthspeak-demo-2026-12-04`
**Status:** student prototype. **Not a medical device. Not clinically validated. Not for real patient data.**

How to read the labels used here:

| Label | Meaning |
| --- | --- |
| **Implemented** | The code exists in the working copy |
| **Tested** | Covered by automated, browser or local-model tests (see section 9 for what that does and does not show) |
| **Experimental** | Runs, but its output must not be relied on |
| **Partial** | Works in a limited way, or has not been verified |
| **Proposed** | An idea or plan. No code exists |

## 0. One-page summary

- A patient describes a health concern by text or voice in English, Hindi or Urdu (Dogri is experimental). Hospital staff review it, set or confirm priority and department, and manage the visit.
- Speech-to-text (Whisper) and translation (IndicTrans2) are pretrained models that run **locally**.
- Chat replies are **fixed templates chosen by rules**. The application has **no large language model or chatbot-style generative AI**, and calls no external AI service. Whisper and IndicTrans2 are neural models that produce a transcript or a translation; they do not write advice or replies.
- Urgency is decided by **deterministic rules**. Two small TF-IDF + Logistic Regression models give **experimental** advice to staff. They were trained only on **synthetic** data.
- The biggest open problem is **emergency detection**: on freshly written sentences the rules still miss many (11 of 20 correct in the latest check).
- The safety, ML and mobile work is on a presentation branch and is **not merged into `main`**.

## 1. Project overview and objectives

**Problem.** Patients may describe symptoms more easily in their own language, by voice, than on an English form. Front-desk staff need a structured, reviewable record.

**Objectives** (what the code aims at):

1. Collect a patient's concern by text or voice in their language.
2. Keep the patient's original words, and produce an English version for staff.
3. Show emergency guidance when the words suggest danger, and flag the intake for staff.
4. Suggest a department. Staff always decide.
5. Support the hospital visit: review, queue, appointments, notifications.

**Explicit non-goals:** diagnosis, prescribing, treatment advice, replacing triage by qualified staff.

## 2. Architecture

```text
Browser (React 18 + Vite, i18next)
   |  HTTP/JSON, Bearer session token
   v
FastAPI backend  (all routes under /api)
   |-- routers   -> request validation, role checks
   |-- services  -> business logic
   |-- ai/       -> rules, dialogue, Whisper, IndicTrans2 (inside the backend process)
   |-- ml/       -> TF-IDF + Logistic Regression (inside the backend process)
   |
   v
PostgreSQL 17 (Docker, bound to 127.0.0.1)
```

### 2.1 Frontend

| Part | Content |
| --- | --- |
| `src/App.jsx` | Main component: page switching by React state (no URL router), landing, login, sign-up, voice, chat, dashboards. About 1,960 lines |
| `src/pages/` | `patient/` (profile, history, visit status, phone, suggestion card), `staff/` (insights, queue, visit workspace), `doctor/`, `admin/`, `auth/` (forgot password) |
| `src/services/` | API client modules; the login token is kept in `sessionStorage` |
| `src/i18n/` | English, Hindi, Urdu (right-to-left), Dogri (hidden unless `VITE_ENABLE_DOGRI=true`) |
| `src/components/` | Shared UI, language switcher |

### 2.2 Backend

| Folder | Content |
| --- | --- |
| `app/routers/` | health, auth, users, admin users, patients, intakes, AI status, departments, visits, kiosks, doctor verification |
| `app/services/` | intake, dialogue, analysis, safety, priority, translation, speech, symptoms, queue, schedules, notifications, audit and others |
| `app/ai/` | `text_processing` (symptoms, negation), `risk_rules`, `urgency`, `guardrails`, `intent_guard`, `dialogue`, `department_classification`, `speech_to_text`, `translation`, `model_loader` |
| `app/ml/` | features, training, loading, recommendation logic, dataset, model files |
| `app/core/` | settings, security, permissions, rate limits, hardening, consent wording |

Main API groups: `auth` (login, logout, password reset), `patients`, `conversations` (messages, transcriptions, submit), `intakes` (list, view, priority, translate, analyse, symptom review, confirm), `queue`, `appointments`, `doctor-schedules`, `notifications`, `dashboard`, `admin/*`, `kiosks`, `ai/status`, `health` (including `health/live`; returns 503 if the database is unreachable).

Models load lazily. If Whisper or IndicTrans2 is missing or fails, the app keeps working: patients can type, and intakes are saved as "translation pending".

**Deployment.** Runs on one development PC. `DEPLOYMENT.md` describes a demo path (static frontend plus HTTPS tunnel to a local backend) and says that a public site talking to a backend was **not verified**.

## 3. Database

PostgreSQL, SQLAlchemy models, 14 Alembic migrations, UUID primary keys. Fixed value lists are also enforced by database CHECK constraints. Clinical records mostly use `ON DELETE RESTRICT`.

| Group | Tables | Purpose |
| --- | --- | --- |
| Accounts | `users`, `auth_sessions`, `password_reset_codes`, `doctor_profiles`, `audit_events` | Logins, roles, sessions, audit trail |
| Patient | `patients`, `consent_records` | Details and versioned consent |
| Intake | `conversations`, `messages`, `audio_transcriptions` | Chat, original words, machine transcripts |
| Review | `intake_records`, `intake_analyses`, `extracted_symptoms`, `intake_revisions` | Submitted record, analysis, staff corrections with history |
| Routing | `departments`, `routing_rules` | 12 default departments and editable draft rules |
| Visit | `queue_entries`, `queue_counters`, `queue_notes`, `doctor_schedules`, `appointments`, `notifications` | Visit management |
| Kiosk | `kiosks` | Registered kiosks and heartbeats |

Key design choices: the patient's `original_text` is kept unchanged; staff edits are stored as revisions; ML advice is stored inside the analysis record, separate from the saved priority.

## 4. Authentication, roles and workflows

### 4.1 Authentication

- Passwords hashed with **Argon2id**.
- Login returns a random opaque token; only its **SHA-256 hash** is stored. Sessions last 8 hours by default.
- Account lockout after repeated failures, plus per-address limits and rate limits on public endpoints.
- Patient password reset by one-time code. SMS through Twilio is coded but **not tested with a real SMS**; the demo prints or shows the code in development mode only.
- No public doctor sign-up. Administrators create doctor accounts; older pending applications get no access until approved.

### 4.2 Roles (enforced on the backend)

| Role | Can | Cannot |
| --- | --- | --- |
| Patient | Register, consent, chat or speak, submit, see own history, visits and appointments | See other patients |
| Staff | Register walk-in patients, review intakes, change priority (with a reason), review symptoms, confirm department, manage queue and appointments | See chats that were not submitted |
| Doctor (verified) | See visits assigned to them, read those intakes (read-only), update consultation status, add notes | Read other intakes |
| Admin | Manage users, departments, routing rules, kiosks, doctor approvals, system health | Read intakes |

### 4.3 Patient workflow

1. Register and give consent (or log in).
2. Type in chat, or record speech, check the transcript and correct it.
3. The assistant asks up to 4 fixed follow-up questions, shows emergency guidance when rules match, and shows a **preliminary** department.
4. "Review and send" submits the intake. **Staff see nothing until this step.**
5. The patient later sees status, queue token and appointments.

A visitor who is not logged in can open the chat screen, but is sent to log in on pressing Send.

### 4.4 Staff and doctor workflow

1. Staff queue lists urgent intakes first, with safety and analysis labels.
2. Staff open an intake: original words, English text, safety panel, extracted symptoms with quoted evidence, department suggestion, experimental ML advice.
3. Staff retry translation or type English if needed, correct symptoms, adjust priority with a reason, confirm the final text and department.
4. Staff create a queue entry or appointment; the assigned doctor sees it and reads the intake.

## 5. Voice pipeline (speech to text)

```text
Browser recording -> upload -> content-based file check -> ffmpeg decode
 -> local Whisper (language chosen by the patient) -> transcript shown to patient
 -> patient edits and approves -> sent as a chat message
```

| Item | Detail |
| --- | --- |
| Default model | `openai/whisper-medium`, pinned revision, on an NVIDIA GPU |
| Whisper Small | Fallback for low-resource computers, used only when chosen explicitly (`start-demo.ps1 -Speech small`). The application never switches by itself |
| Language handling | The patient's selected language is passed to Whisper, to avoid Hindi/Urdu confusion |
| Dogri | Whisper has no Dogri setting; the Hindi setting is used and the app says so. An optional "suggested, not verified" respelling can be accepted or rejected |
| Limits | 10 MB, 120 seconds; webm, ogg, wav, mp3, m4a |
| Storage | Raw audio deleted after transcription by default; transcript, model id, duration and an audio hash are kept |

**Small against Medium** 3 December 2026. 144 computer-generated recordings (16 made-up English sentences, 3 Windows voices,
3 speaking speeds), each also tested with added noise, lowered volume or added silence. **These are
synthetic voices, not patients.** Hindi, Urdu and Dogri speech were **not measured** (no test audio).
Scripts: `backend/tools/make_synthetic_speech.ps1` and `backend/tools/evaluate_speech.py`; full
transcripts: `docs/evaluation/speech_synthetic_en_2026-12-03.json`.

| Added condition (144 clips each) | Word errors, Small / Medium | Medicine names kept (of 54), Small / Medium |
| --- | --- | --- |
| Clean | 0% / 0% | 54 / 54 |
| Quiet | 0% / 0% | 54 / 54 |
| 3 s silence before and after | 0.2% / 0.2% | 52 / 52 |
| Moderate noise (10 dB) | 3.9% / 1.2% | 43 / 49 |
| Heavy noise (0 dB) | 44.0% / 10.3% | 22 / 35 |

| Over all 720 clips | Small | Medium |
| --- | --- | --- |
| Word error rate | 9.6% | 2.3% |
| Character error rate | 7.0% | 1.5% |
| Symptoms kept | 430 of 450 | 444 of 450 |
| Negation word kept | 269 of 270 | 270 of 270 |
| Numbers kept | 348 of 360 | 346 of 360 |
| Medicine names kept | 225 of 270 | 244 of 270 |
| Typical time per short clip (GPU) | 0.27 s | 0.50 s |
| Peak GPU memory (speech model only) | 0.9 GB | 2.5 GB |

- On clean speech the two models did equally well. Medium's advantage appeared **only with added noise**.
- Numbers were not better with Medium (two fewer kept than Small).
- In heavy noise **both models produced wrong, fluent-looking sentences**, including wrong medicine
  names. The patient's review of the transcript remains necessary.
- On noise with no speech both still returned text. On pure silence Small returned a word and Medium
  returned only punctuation, which the application rejects as "no speech".
- A 45-second recording was transcribed without errors by both.
- Decoding settings were not changed: an earlier trial of beam search, temperature fallback and a
  no-speech threshold showed no gain.

## 6. Translation pipeline (IndicTrans2)

| Item | Detail |
| --- | --- |
| Model | `ai4bharat/indictrans2-indic-en-dist-200M`, local, pinned revision (a larger 1B model can be configured; it is not in use) |
| Direction | Hindi, Urdu, Dogri **to English** only. English is not translated |
| When | During the chat (for the rules) and for the submitted intake |
| Method | Split into sentences, translate in batches, rebuild lines |
| Safety net | A small literal Hindi/Urdu symptom word list works alongside the model, and alone if the model is unavailable |
| Checks | Staff are warned if a negation word or a number appears to be lost, or if Hindi/Urdu was typed in Latin letters |
| Failure | Intake stays saved as pending or failed; staff can retry or type the English |

The original text is never modified. The checks flag some translation losses; **they do not show a translation is correct.** No fluent speaker has reviewed translation quality. The model's own code is executed on load (`trust_remote_code`), which is why the revision is pinned.

## 7. Machine learning (what is actually implemented)

Two scikit-learn pipelines: **TF-IDF** (words 1-2 and character 3-5 groups) followed by **Logistic Regression**.

| Model | Output | Confidence threshold |
| --- | --- | --- |
| Department | 1 of 12 departments | 0.60 |
| Priority | routine or urgent | 0.80 |

### 7.1 Dataset

- File: `backend/app/ml/data/synthetic_triage_v1.csv`. **Entirely synthetic.** Not patient data, not clinician-labelled.
- Written by an AI coding assistant (Claude). This was a development-time activity; no generative model is part of the running application.
- English only. 432 rows written (18 scenarios per department, two wordings each); 10 were dropped because text preparation left nothing, giving **422 rows in 214 groups**: 281 routine, 141 urgent.
- Split by group: 317 training rows, 105 test rows.

### 7.2 Results on the synthetic test rows (**not clinical accuracy**)

| Measure | Department | Priority |
| --- | --- | --- |
| Accuracy | 0.533 | 0.810 |
| Macro F1 | 0.525 | 0.786 |
| Always guessing the largest class | 0.076 | 0.676 |
| Existing rules on the same rows (at training time) | 0.267 | 0.676 |
| Five-fold accuracy, mean (range) | 0.464 (0.42-0.52) | 0.829 (0.80-0.86) |
| Accuracy on own training rows | 1.000 | 1.000 |
| At the threshold: share answered / accuracy when answered | 28% / 0.83 | 47% / 0.98 |

Priority detail: of 34 "urgent" test rows the model found 25 and missed 9 (recall 0.735); it also marked 11 of 71 routine rows urgent. The urgency rules, as they were at training time, matched very few of the writer's "urgent" rows (recall 0.059), which suggests the writer's idea of "urgent" and the rules' red flags are quite different. **A hospital definition of "urgent" is needed.** The rules have changed since and this comparison was not recomputed.

Weakest departments (F1): psychiatry 0.15, neurology 0.36, urology 0.43, general medicine 0.43.

### 7.3 Weaknesses

- One author wrote both training and test rows, so the test score is **not independent evidence**.
- Perfect training scores against much lower test scores: **overfitting** on a small dataset.
- The priority model leans on writing style ("severe", "sudden" against "mild", "little").
- Hindi, Urdu and Dogri reach the model only through machine translation.
- Probabilities are model outputs, not a measure of clinical correctness.

### 7.4 How the output is used

```text
submit -> rules set the saved priority -> translation -> rule-based extraction and
department suggestion -> ML advice added to the analysis -> staff view
```

**Department (experimental suggestion).** Used only to **fill a gap**: when the rules matched nothing, recognised no health concern, or tied, and the model is confident. It never replaces a department the rules matched; a confident disagreement is shown to staff. Staff confirm the department in every case. ML is not used for the department shown during the chat.

**Priority (shadow only).** Computed, stored and shown to staff as "not used". **No code reads it to set, raise or lower the saved priority.** If an emergency rule matched, the stored recommendation says "urgent (emergency rule)" even when the model said routine.

**Failure.** If models are missing, disabled, changed (hash check) or built with another library version, the rules work without them. Model files are not committed to Git and must be rebuilt with `python -m app.ml.train`. They are pickle files, so the folder must be protected like source code.

## 8. Safety architecture

### 8.1 Layers

| Layer | What it does |
| --- | --- |
| Symptom extraction | Finds symptoms and marks each current, uncertain, denied, historical or about another person |
| Urgency rules | Red flags (chest pain, breathing difficulty, fainting) and hospital "attention" phrases |
| Risk rules (provisional) | Self-harm, overdose or poisoning, stroke-like signs, severe bleeding, another person's emergency |
| Guardrails | Other-script, romanised text, failed translation, instruction-like text and failure fallbacks; the safe default is to warn |
| Input guard | Politely redirects off-topic or unsafe requests; never holds back a health message |
| Saved priority | Urgent or Normal. The system can only **raise** it; only staff can change it, with a reason that is audited |
| Staff review | Original words, why it was flagged, and who appears to be affected |

If the reply logic crashes, a fixed safety reply is sent and the patient's message is still saved. If the database is down, the error message still tells the patient to call 112.

### 8.2 Negation and context handling

Handled in tested cases: "I don't feel any chest pain", "Chest pain? No.", "The doctor asked if my face was drooping and I said no", "I don't have chest pain, but my father does", "My father does not have chest pain, but I do", past events, long-standing conditions and family history.

Design principle: **a symptom is removed only when the wording is clear. Otherwise it stays and is marked unclear.** Questions and "what if" wording about signs still escalate but are marked unclear, and staff see "Not clearly stated" when a red-flag symptom is only uncertain.

### 8.3 Emergency escalation

1. The reply shows emergency guidance with 112. When the affected person is someone else or not named, the wording does not claim it is the patient.
2. After submission the intake is saved as **Urgent** with reasons.
3. Staff read the original words and decide.

**The system does not call anyone, alert staff in real time, or show staff a chat that has not been submitted.**

### 8.4 False positives and false negatives

Fresh-sentence checks, each written by the same author as the rules (so **not independent validation**):

| Check | Correct on first run |
| --- | --- |
| Stroke-sign and bleeding sentences, before any rule change | 8 of 22 |
| A second set, after the first rule additions | 7 of 17 |
| A third set, after the latest fixes | **11 of 20** (6 of 12 emergencies missed; 3 of 8 harmless sentences flagged) |

Examples still **missed**:

- "Grandma's upper lip has slumped on one side."
- "The corner of my mouth won't lift when I smile."
- "Dad is talking gibberish all of a sudden."
- "She suddenly cannot form words."
- "My brother's leg is gushing blood."
- "The towel is full of blood and it keeps coming."

Examples **wrongly flagged**:

- "Someone asked whether my speech was slurred. I said no."
- "I cut my wrist band off."
- "Chest pain? No. Just a mild cold."

Deliberate trade-offs: "Can chest pain be serious?" is treated as a stated symptom; "I cut my wrist on glass" with no mention of bleeding is treated as an accident; after a "no", wording the rules cannot read keeps the symptom visible.

**Hand-written rules cannot cover how people really speak. Silence from them must not be read as "safe".**

## 9. Testing evidence (latest run: 3 December 2026)

These results are from the current code; they were not re-run to write this document.

### 9.1 Automated backend tests (pytest, separate test database)

| Run | Passed | Failed | Skipped |
| --- | --- | --- | --- |
| Normal | 1,236 | 0 | 10 |
| With ML forced on (excluding the ML test file; run before the Medium change) | 1,179 | 0 | 10 |

Speech and translation are mostly replaced by stand-ins here.

### 9.2 Real local-model tests

`test_speech.py`, `test_dogri.py`, `test_language_pipeline.py` with real models enabled (re-run with Whisper Medium): **87 passed, 0 failed** (only 10 of these load a real model; the rest of those files use stand-ins). The language pipeline runs a small set of synthetic English, Hindi and Urdu sentences through chat, translation, rules and staff view. The Hindi and Urdu sentences are **unreviewed**. In that pipeline Dogri outcomes are reported, not asserted; five other tests check key words in real Dogri translations.

### 9.3 Browser tests (headless Edge, throwaway database)

**294 of 294 checks passed** in 16 suites:

| Suite | Checks | Suite | Checks |
| --- | --- | --- | --- |
| 03 login and sign-up | 13 | 11 real translation | 12 |
| 04 intake review | 16 | 12 chat, profile, OTP | 29 |
| 05 voice (synthetic English audio) | 11 | 13 Dogri | 29 |
| 06 structured intake | 12 | 14 priority, evidence, guard | 22 |
| 07 queue and appointments | 15 | 16 safety visibility (AI off) | 12 |
| 08 languages and kiosk | 24 | 17 ML advice | 9 |
| 09 symptoms and history | 12 | 18 emergency notice | 17 |
| 10 script hint | 11 | 19 mobile layout | 50 |

Suite 18 tested the static emergency banner. The banner and that suite were removed on 3 December 2026, after this run.

**Not run:** suite 15 (doctor roles, demo OTP) needs the original database container. The combined runner `run-all.mjs` was not run as a whole.

### 9.4 What testing does **not** show

No testing with real patients, real clinicians, real recordings, real phones, screen readers, load, or an independent security review. Passing tests mean the tested examples behave as written.

## 10. Features completed (implemented and tested with synthetic data)

- Patient registration, login, versioned consent, profile, history, password reset (demo delivery).
- Four roles with backend permission checks.
- Text chat with follow-up questions and preliminary department.
- Voice recording, local transcription, patient review before sending.
- Rule-based symptom extraction with quoted evidence.
- Saved Urgent/Normal priority with audited staff changes.
- Staff review, symptom correction, confirmation and revision history.
- Queue, doctor schedules, appointments, in-app notifications, dashboards.
- Departments and routing rules management, user management.
- Kiosk registration, heartbeat and idle logout; system health.
- English, Hindi and Urdu interface, including right-to-left Urdu.
- Mobile layout fixes (360 px, 375 px, desktop, simulated).
- Experimental ML advice with hash-checked model loading.

## 11. Partially completed

| Feature | What is missing |
| --- | --- |
| Emergency detection | Provisional rules with known misses; no clinical review |
| Hindi and Urdu | Machine translation and word lists not reviewed; speech accuracy unmeasured; UI strings need native review |
| Dogri | Experimental and hidden by default; no reviewed wording; consent shown in Hindi |
| Emergency banner | Removed on 3 December 2026; advice only in chat safety replies |
| Department ML | Works, but synthetic data and weak accuracy |
| Priority ML | Shadow only; no evaluation on real cases |
| Whisper Medium | Default; accuracy measured on synthetic English voices only |
| SMS | Twilio code untested; notifications are in-app only |
| Consent | Wording is a **draft**, awaiting legal, privacy and clinical approval |
| Deployment | One development PC; public hosting not verified |

## 12. Planned or proposed, **not implemented**

- Clinician-labelled dataset and retraining.
- Staff view of unsubmitted chats or live alerts (**deliberately not built**: needs hospital approval and new consent wording).
- Field-level encryption of health data (discussed, paused; nothing built).
- A large language model such as Gemma (an earlier idea; not implemented or downloaded). **Any older project document that describes it is out of date.**
- Reviewed translations of the safety messages.
- Real SMS or messaging notifications.
- Production hosting, backups, monitoring.

## 13. Known bugs, limitations and risks

| # | Item | Impact |
| --- | --- | --- |
| 1 | Emergency rules miss many phrasings (section 8.4) | **High**: a real emergency could be saved as Normal |
| 2 | Staff see nothing until the patient submits | **High**: an urgent chat can sit unseen |
| 3 | The safety, ML and mobile work is on a presentation branch, not yet merged or reviewed by a second person | Medium: `main` is behind |
| 4 | ML trained and tested on one author's synthetic text | High if anyone trusts the numbers |
| 5 | Hindi/Urdu/Dogri quality unverified | High for those patients |
| 6 | No real-voice or noisy-clinic speech testing | Medium to high |
| 7 | `src/App.jsx` is very large | Medium: harder to maintain |
| 8 | Rate limits are held in memory per server process | Medium in a real deployment |
| 9 | Speech needs a GPU for acceptable speed with larger models | Medium |
| 10 | Dependence on a gated Hugging Face model for translation | Setup friction; licence terms to confirm |

## 14. Privacy, consent and security

**In place**

- Consent is versioned and required; it is re-checked on messages, transcription and submission, and can be withdrawn.
- AI inference is local: patient audio and text are not sent to an outside AI service.
- Raw audio deleted after transcription by default.
- Argon2id passwords, hashed session tokens, lockout, rate limits.
- Role checks on the backend; doctors limited to assigned patients; admins cannot read intakes.
- Security headers, no-cache on API responses, CORS allow-list, upload size and content checks, control-character rejection.
- Query strings removed from access logs; audit events for sensitive actions.
- Production start refused if development settings or example secrets remain.

**Not in place or not verified**

- **No application-level encryption of stored health data.** Text is plain in the database. The system is **not** end-to-end encrypted.
- HTTPS and encryption at rest depend on deployment, which has not been done.
- Unsubmitted chats are **stored** in the database although staff cannot see them. A retention rule is needed.
- No automatic retention or deletion of patient records; maintenance tasks cover only old sessions and kept audio.
- No legal or privacy review for health-data law (for India, for example the DPDP Act); no penetration test.
- If a real SMS provider is enabled, phone numbers and one-time codes go to that provider.

## 15. Proposed next phase (**proposals only**)

| Step | Work | Needs |
| --- | --- | --- |
| 0. Now | Review the presentation branch before merging it; run suite 15 safely | Team review |
| 1. Safety ownership | Hospital definition of "urgent"; clinician review of rules; decide what happens to unsubmitted urgent chats | Mentor, clinician |
| 2. Independent evaluation | Sentences written by people who have not seen the rules; measure misses and false alarms; include Hindi and Urdu | Volunteers, fluent speakers |
| 3. Language review | Review safety messages, consent, UI strings (`backend/TRANSLATION_REVIEW.md`) | Fluent speakers |
| 4. Data | Ethics approval, then consented, de-identified, clinician-labelled data; retrain; evaluate on a separate set | Institution |
| 5. Speech | Consented recordings in each language and accent; choose model and hardware | Participants, GPU |
| 6. Deployment readiness | Managed database, HTTPS, encryption, retention, backups, security and privacy review | Institution |

## 16. Questions for the mentor

**Scope**

1. Should this stay a demonstration prototype, or aim at a supervised pilot? What evidence would a pilot need?
2. What should be cut so that the remaining parts can be done well?

**Safety**

3. Are hand-written rules an acceptable safety net for a student project, given the miss rate? What alternative should be studied?
4. Who can define "urgent" and review the rules?
5. Should the patient be asked directly ("Is this happening now?", "Who is affected?") instead of inferring it from free text?
6. Should staff be alerted about unsubmitted urgent chats, and what consent and duty of care would that create?

**ML**

7. Is TF-IDF + Logistic Regression a suitable baseline for the report? What comparison is expected?
8. Is there any legitimate route to labelled data? Is ethics approval needed?
9. Should the priority model be kept at all while the data is synthetic?
10. Which metrics matter most (for example missed-urgent rate over accuracy)?

**Languages and speech**

11. Who can review Hindi, Urdu and Dogri? Should Dogri stay in scope?
12. Medium needs a GPU for acceptable speed. Is that acceptable for a hospital setting?

**Privacy and academic**

13. Which privacy requirements must be met before any real user tries it?
14. How should AI coding assistance, including the synthetic data written by an AI assistant, be disclosed in the report?
