# Model Test Report — HealthSpeak AI

**Status:** student prototype. **Not clinically validated. Not a medical device.**
**Results recorded:** 3 December 2026, on the development working copy (last commit `80570ec` plus uncommitted work). The Whisper size comparison is from 2 December 2026.
**Data:** synthetic only. No real patients, recordings or health records.

Every number below describes the listed examples only. None of it is evidence of clinical accuracy or safety.

## 1. Components and their status

| Component | Type | Status |
|---|---|---|
| Whisper `openai/whisper-small` (pinned) | Pretrained speech-to-text, local | Implemented; tested on synthetic English audio only |
| Whisper Medium | Same, larger | Experimental: compared once; optional, not the default (`start-demo.ps1 -Speech medium`) |
| IndicTrans2 `ai4bharat/indictrans2-indic-en-dist-200M` (pinned) | Pretrained translation, local; Hindi/Urdu/Dogri to English | Implemented; tested on a few synthetic sentences; quality unreviewed |
| Department model | TF-IDF + Logistic Regression | Experimental suggestion; staff confirm |
| Priority model | TF-IDF + Logistic Regression | Experimental, **shadow only**; never changes the saved priority |
| Emergency, urgency and negation rules | Deterministic, hand-written | Implemented; partial coverage; no clinical review |
| Generative large language model | None | Not implemented. Replies are fixed templates |

Whisper and IndicTrans2 are neural models that produce a transcript or a translation. They were not trained or fine-tuned in this project, and they do not write advice or replies.

## 2. Test runs

| Run | Passed | Failed | Skipped |
|---|---:|---:|---:|
| Backend tests, normal | 1,232 | 0 | 10 |
| Backend tests, ML forced on (ML test file excluded) | 1,179 | 0 | 10 |
| `test_speech.py`, `test_dogri.py`, `test_language_pipeline.py`, real models enabled | 87 | 0 | not recorded |

Durations were not recorded for this report. In the normal run, speech and translation are mostly replaced by stand-ins.

### What in the 87 actually used a real model

By reading the test code, 10 of the 87 test cases load a real model; the rest use stand-ins.

| Test | Cases | What it checks | Limit |
|---|---:|---|---|
| Real Whisper transcription | 1 | Three phrases appear in the transcript of one computer-generated English recording | One voice, English, clean audio |
| Real IndicTrans2, Dogri | 5 | Expected key words appear in the English output | Five unreviewed sentences; key words only |
| Language pipeline, English / Hindi / Urdu | 3 (16 sentences each) | Chat, translation, rules and staff view give the expected Urgent/Normal result; urgent replies contain 112 | Sentences unreviewed, written by an AI assistant, and also used during development |
| Language pipeline, Dogri | 1 (3 sentences) | Prints the outcome | **No urgency assertion** |

Hindi and Urdu **speech** has not been tested.

### Browser tests

294 of 294 checks passed in 16 suites (headless Edge, throwaway database), including real translation (suite 11), voice with synthetic English audio (05), ML advice (17), emergency notice (18) and mobile layout (19, simulated screen sizes). Suite 15 was **not run** (needs the original database container). `run-all.mjs` was not run as one command.

## 3. Emergency rule checks

Freshly written sentences, scored on first run, written by the same author as the rules (**not independent validation**).

| Check | Correct on first run |
|---|---|
| Stroke-sign and bleeding sentences, before any rule change | 8 of 22 |
| Second set, after the first rule additions | 7 of 17 |
| Third set, after the latest fixes | **11 of 20** (6 of 12 emergencies missed; 3 of 8 harmless sentences flagged) |

The three sets differ, so they do not measure improvement precisely.

**Missed:**

- "Grandma's upper lip has slumped on one side."
- "The corner of my mouth won't lift when I smile."
- "Dad is talking gibberish all of a sudden."
- "She suddenly cannot form words."
- "My brother's leg is gushing blood."
- "The towel is full of blood and it keeps coming."

**Wrongly flagged:**

- "Someone asked whether my speech was slurred. I said no."
- "I cut my wrist band off."
- "Chest pain? No. Just a mild cold."

A missing flag must not be read as "safe".

## 4. Whisper Small and Medium comparison

Development session of 2 December 2026; **the harness and outputs are not stored in the repository and it was not re-run.** 210 clips per model: 14 invented English sentences, 5 computer-generated voices, three noise levels, GPU.

| Measure | Small | Medium |
|---|---:|---:|
| Word errors, all clips | 6.8% | 2.8% |
| Word errors, heavy noise | 16.8% | 6.2% |
| Symptoms kept (of 285) | 244 | 269 |
| Typical time per short clip (GPU) | 0.28 s | 0.47 s |

On CPU, Medium was about three times slower. Both produced junk text on silence or noise. This says nothing about real voices or about Hindi, Urdu or Dogri speech.

## 5. TF-IDF + Logistic Regression

Features: word 1-2 and character 3-5 groups. Dataset `backend/app/ml/data/synthetic_triage_v1.csv`: **entirely synthetic**, English, written by an AI coding assistant (Claude), not clinician-labelled. 432 rows written, 422 used, 214 groups, 281 routine and 141 urgent; split by group into 317 training and 105 test rows.

| Measure (synthetic test rows) | Department (12 classes) | Priority (2 classes) |
|---|---:|---:|
| Accuracy | 0.533 | 0.810 |
| Macro F1 | 0.525 | 0.786 |
| Always guessing the largest class | 0.076 | 0.676 |
| Rules on the same rows (at training time) | 0.267 | 0.676 |
| Five-fold accuracy, mean (range) | 0.464 (0.42-0.52) | 0.829 (0.80-0.86) |
| Accuracy on own training rows | 1.000 | 1.000 |
| Confidence threshold | 0.60 | 0.80 |
| At the threshold: share answered / accuracy when answered | 28% / 0.83 | 47% / 0.98 |

- Priority: 25 of 34 urgent test rows found, 9 missed (recall 0.735); 11 of 71 routine rows marked urgent.
- Weakest departments (F1): psychiatry 0.15, neurology 0.36, urology 0.43, general medicine 0.43.
- Perfect training scores against much lower test scores show overfitting. One author wrote both splits, so the test score is not independent evidence.
- The rules have changed since training; the rules baseline was not recomputed.

## 6. Limitations of the pretrained models

### Whisper
- Quality varies by language. It has no Dogri setting; the Hindi setting is used for Dogri.
- Expect trouble with noise, overlapping speakers, quiet recordings, accents, fast speech, medical words and code-switching.
- It can produce text from silence or noise.
- A correct-looking transcript can still omit or change a symptom, medicine, negation or duration, so the patient checks it before sending.

### IndicTrans2
- Quality depends on dialect, spelling, informal speech, mixed or romanised text and medical wording.
- It can lose negation, severity, duration or who the symptom belongs to. The app warns about some lost negations and numbers, which does not show a translation is correct.
- The model's own code runs on load (`trust_remote_code`), so the revision is pinned.

## 7. Not tested

Real patients or clinicians; real recordings; Hindi, Urdu or Dogri speech; fluent-speaker review; independent test sentences; real phones or screen readers; load; independent security review.

## 8. How to re-run

From `backend` in PowerShell (PostgreSQL running):

```powershell
..\.venv\Scripts\python.exe -m pytest -q
$env:HEALTHSPEAK_AI_TESTS="1"
..\.venv\Scripts\python.exe -m pytest -q tests/test_speech.py tests/test_dogri.py tests/test_language_pipeline.py
```

The ML figures are produced by `python -m app.ml.train`, which **rewrites the local model files**. Record new results with their date; do not reuse the numbers above after code or data changes. Keep failed cases visible: do not delete them to raise a pass rate.
