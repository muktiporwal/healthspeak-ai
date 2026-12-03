# Triage training data

## `synthetic_triage_v1.csv` is SYNTHETIC

**Not patient data. Not clinician-labelled. Not clinically validated. No accuracy measured on it says
anything about real patients.** It exists so the training, loading and inference pipeline can be built and
tested before real labelled data is available.

- Written by hand by an AI coding assistant (Claude), not by patients or clinicians.
- Labels are the writer's own intention when writing each scenario. They were **not** produced by running
  the routing rules or the emergency rules, but the writer knew those rules, so the data is not independent
  of them.
- English only. Hindi / Urdu / Dogri reach the model only through machine translation.
- Each scenario has two paraphrases sharing one `group`. A group is never split between training and test.

## How it was generated

- For each of the 12 existing department codes: 18 scenarios (6 urgent, 12 routine), each written twice in
  different words = 432 rows. Written in one sitting by one author, then converted to CSV by a one-off
  script. The CSV is the source of truth.
- No rows come from patients, records, websites, other datasets or program output.
- Check that labels were not copied from the rules: the department label equals the rule classifier's output
  on 23% of rows and the priority label on 69% (about the share of routine rows).

## Known weaknesses (audit of 2026-12-03)

- One author wrote both the training and the test rows, so the test score is not independent evidence.
- Both models score 1.000 on their own training rows against 0.53 (department) and 0.81 (priority) on test
  rows: they overfit a small dataset.
- The priority model leans on how the text was written ("severe", "very", "sudden" against "mild",
  "little", "want"), not on clinical judgement.
- Ten rows were dropped after the first evaluation (the runtime would not ask the model about them) and the
  models were retrained once; accuracy moved from 0.51 to 0.53 on a slightly different split.
- No leakage found: no scenario group or identical text on both sides, and the closest test/training pair
  has word cosine 0.48.

Do not add rows or tune settings just to raise these numbers.

## Schema (replace the rows with reviewed data, keep the columns)

| column | meaning |
|---|---|
| `id` | unique row id |
| `group` | rows that describe the same case (paraphrases, same patient) share it |
| `text` | the patient's own description, in English |
| `department` | a department `code` that exists in the `departments` table |
| `priority` | `routine` or `urgent` |
| `label_source` | `synthetic`, `clinician`, `external:<name>` |
| `reviewed_by` | role or initials of the clinical reviewer; empty if not reviewed |

Retrain from `backend/`:  `python -m app.ml.train --data app/ml/data/<file>.csv`

Keep clinician-labelled data in its own file: training stops if one file mixes `synthetic` with any other
`label_source`.

Rows for which the text preparation (`app/ml/features.py`) leaves nothing are not used for training or
testing, because the application would not ask the model about them either. They are listed in
`evaluation.json`. Some are extraction errors ("my cough has not cleared" is read as a denied cough).

Never put real patient text in this folder: it is part of the source repository.

## Datasets looked at and not used (checked 2026-12-03)

- **MTSamples**: clinicians' dictated reports (consults, discharge summaries, radiology), not patient
  descriptions; about 40 specialties, many of them report types. The source site permits printing, sharing
  and linking "for educational purposes" and states no licence for model training, although a Kaggle copy
  is labelled CC0. Not downloaded.
- **Symptom2Disease** (Kaggle): listed as CC0, about 1,200 short descriptions labelled with 24 *diseases*,
  not departments; no statement of where the text came from was found, and the dataset page could not be
  read. Using it would need a clinician-approved disease-to-department mapping. Not downloaded.

## Before any clinical use

1. Real, consented, de-identified descriptions, labelled by clinicians, ideally by two with agreement
   measured.
2. A written definition of "urgent" owned by the hospital.
3. A test set collected separately in time or place, including translated Hindi / Urdu / Dogri.
4. Evaluation of missed urgent cases, calibration and per-group performance, and sign-off.
