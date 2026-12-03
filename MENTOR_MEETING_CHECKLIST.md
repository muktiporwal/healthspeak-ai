# Mentor Meeting Checklist

## Say these up front

- [ ] It is a prototype, **not clinically validated**, tested only with synthetic data.
- [ ] No large language model or chatbot-style generative AI. Replies are fixed templates; Whisper and IndicTrans2 run locally.
- [ ] Priority ML is **shadow only**; it never changes the saved priority. Emergency rules decide.
- [ ] ML data is **synthetic**, written by an AI coding assistant. The scores are not clinical accuracy.
- [ ] The emergency rules still miss a lot: **11 of 20** on the latest fresh sentences (same author, not independent).
- [ ] Tests: 1,232 backend passed (10 skipped), 87 in the real-model files (only 10 of them load a real model), 294/294 browser checks; suite 15 not run.
- [ ] The latest work is on branch `presentation/healthspeak-demo-2026-12-04`, **not merged into `main`**.

## Questions to ask, most important first

1. [ ] **Safety:** Is a rule-based safety net acceptable given its miss rate? What should I try instead or in addition?
2. [ ] **Urgency:** Who can define "urgent" and review the rules?
3. [ ] **Scope:** Demonstration only, or a supervised pilot? What should I drop to do the rest well?
4. [ ] **Unsubmitted chats:** Staff cannot see them. Should that change, and who approves the consent wording?
5. [ ] **Data:** Is there a route to clinician-labelled, consented data? Do I need ethics approval?
6. [ ] **Evaluation:** Which metrics and baselines do you expect? Can others write independent test sentences?
7. [ ] **Priority ML:** Keep it in shadow mode, or remove it until real data exists?
8. [ ] **Languages:** Who can review Hindi, Urdu and Dogri? Should Dogri stay in scope?
9. [ ] **Privacy:** What must be in place (encryption, retention, legal review) before any real user?
10. [ ] **Disclosure:** How should I report AI coding assistance and the AI-written synthetic data?

## Ask for approval

- [ ] Merging the presentation branch into `main` after review.
- [ ] The shorter emergency notice wording: "Contact emergency services directly. Do not wait for HealthSpeak AI: staff see this chat only after you send it."

## Before the meeting

- [ ] Rehearse the demo with **made-up** sentences only; make one voice recording first, since the first one loads the model.
- [ ] On the demo laptop, follow `LAPTOP_SETUP.md` and run `start-demo.ps1` (not yet tried on the laptop itself).
- [ ] Check that older PDFs or slides do not still describe a Gemma-based design.
- [ ] Be ready to show one case that works **and** one the rules miss.

## Decisions and actions from the meeting

| Decision or action | Owner | Due |
| --- | --- | --- |
| | | |
| | | |
| | | |
