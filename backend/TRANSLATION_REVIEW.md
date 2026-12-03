# Safety wording awaiting fluent-speaker review

Nothing below has been checked by a fluent speaker. It was drafted by an AI coding assistant. Do not rely on it
with real patients until a fluent speaker (ideally with clinical input) has reviewed and signed off each item.

## 1. Patient-facing message: `urgent_other` (`app/ai/dialogue_text.py`)

Shown when the possible emergency is about someone else, or nobody said who.

English source: "What you described may be an emergency for the person affected. Do not wait: call {number} now, or take them to the nearest emergency department."

| Language | Current draft (`{number}` becomes the emergency number) | Status |
| --- | --- | --- |
| Hindi (`hi`) | आपने जो बताया है, वह उस व्यक्ति के लिए आपात स्थिति हो सकती है। इंतज़ार न करें: अभी {number} पर कॉल करें या उन्हें नज़दीकी आपातकालीन विभाग ले जाएँ। | NOT REVIEWED |
| Urdu (`ur`) | آپ نے جو بتایا ہے، وہ اس شخص کے لیے ہنگامی صورتحال ہو سکتی ہے۔ انتظار نہ کریں: ابھی {number} پر کال کریں یا انہیں قریبی ایمرجنسی ڈیپارٹمنٹ لے جائیں۔ | NOT REVIEWED |
| Dogri, experimental (`doi`) | तुसें जो दस्सेआ ऐ, ओह् उस माह्नू आस्तै इमरजेंसी होई सकदी ऐ। देर नेईं करो: हुन्नै {number} पर फोन करो जां उनेंगी नेड़ले इमरजेंसी विभाग च लेई जाओ। | NOT REVIEWED |

Please check: the meaning matches; it does not suggest the patient is the one affected; the instruction to call is
unambiguous and the tone is right.

## 2. Emergency banner: English only, needs a translation (`src/components/EmergencyNotice.jsx`)

- "Emergency: call 112"
- "Contact emergency services directly. Do not wait for HealthSpeak AI: staff see this chat only after you send it."

No Hindi, Urdu or Dogri version exists. None should be added without a reviewer.

## 3. Words the rules look for (never shown to patients, but they decide what is escalated)

| Where | What | Status |
| --- | --- | --- |
| `app/ai/risk_rules.py` `_NATIVE`, `_NATIVE_PAST`, `_NATIVE_NOW`, `_NATIVE_NEGATION` | self-harm, overdose, time and denial words | NOT REVIEWED |
| `app/ai/guardrails.py` `_NATIVE_DANGER` | other danger words | NOT REVIEWED |
| `app/ai/dialogue.py` `_asked_no` | reads "<symptom>? <no>" as a denial (uses `NEGATION_AFTER`, allows a leading "ji") | NOT REVIEWED |
| `tests/test_language_pipeline.py`, `tests/test_emergency_signs.py` | Hindi and Urdu test sentences | NOT REVIEWED |

Hindi and Urdu results in tests also depend on the local translation model, and a handful of sentences do not show
that either language is covered. Dogri stays experimental and is hidden unless `VITE_ENABLE_DOGRI=true`.
