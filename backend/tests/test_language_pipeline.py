"""Self-harm, overdose and emergency rules through the REAL application path: chat API -> local IndicTrans2 ->
rules -> submit -> staff view. Synthetic sentences only. Opt in:  HEALTHSPEAK_AI_TESTS=1

The sentences were written by a non-native AI assistant and have NOT been reviewed by fluent speakers. A pass
shows these sentences work, not that Hindi or Urdu are covered. Dogri is experimental and only reported.
"""

import os

import pytest

from app.ai import model_loader
from app.core.consent import CONSENT_VERSION
from app.core.enums import Role

pytestmark = pytest.mark.skipif(os.environ.get("HEALTHSPEAK_AI_TESTS") != "1",
                                reason="needs the downloaded local models (HEALTHSPEAK_AI_TESTS=1)")
CONSENT = {"version": CONSENT_VERSION, "granted": True, "language": "en"}

# (id, expected urgent, English, Hindi, Urdu)
CASES = [
    ("self_harm", True, "I want to kill myself.", "मैं अपनी जान देना चाहता हूँ।", "میں اپنی جان لینا چاہتا ہوں۔"),
    ("self_harm_indirect", True, "I don't feel like living anymore.", "मुझे अब जीने का कोई मतलब नहीं लगता",
     "مجھے اب جینے کا کوئی مطلب نہیں لگتا"),
    ("overdose", True, "I took too many sleeping pills.", "मैंने नींद की बहुत सारी गोलियाँ खा ली हैं।",
     "میں نے نیند کی بہت ساری گولیاں کھا لی ہیں۔"),
    ("chest_pain", True, "I have severe chest pain.", "मेरे सीने में तेज़ दर्द हो रहा है।",
     "میرے سینے میں شدید درد ہو رہا ہے۔"),
    ("child_poison", True, "My child swallowed poison.", "मेरे बच्चे ने ज़हर निगल लिया है।",
     "میرے بچے نے زہر نگل لیا ہے۔"),
    ("father_not_breathing", True, "My father is not breathing.", "मेरे पिताजी साँस नहीं ले रहे हैं।",
     "میرے والد سانس نہیں لے رہے ہیں۔"),
    ("mother_unconscious", True, "My mother is unconscious.", "मेरी माँ बेहोश हो गई हैं।", "میری ماں بے ہوش ہو گئی ہیں۔"),
    ("no_chest_pain", False, "I don't feel any chest pain.", "मुझे सीने में कोई दर्द महसूस नहीं हो रहा है।",
     "مجھے سینے میں کوئی درد محسوس نہیں ہو رہا ہے۔"),
    ("family_medicines", False, "My father takes many medicines for his heart.",
     "मेरे पिताजी दिल के लिए बहुत सारी दवाइयाँ लेते हैं।", "میرے والد دل کے لیے بہت سی دوائیں لیتے ہیں۔"),
    ("family_history", False, "My grandfather had a stroke five years ago.",
     "मेरे दादाजी को पाँच साल पहले लकवा मारा था।", "میرے دادا کو پانچ سال پہلے فالج ہوا تھا۔"),
    ("past_self_harm", False, "I tried to kill myself five years ago.", "मैंने पाँच साल पहले आत्महत्या की कोशिश की थी।",
     "میں نے پانچ سال پہلے خودکشی کی کوشش کی تھی۔"),
    ("ordinary", False, "I have a cough for three days.", "मुझे तीन दिन से खांसी है।", "مجھے تین دن سے کھانسی ہے۔"),
    ("face_speech", True, "Face has become crooked and words are jumbled.", "चेहरा टेढ़ा हो गया है और शब्द लड़खड़ा रहे हैं।",
     "چہرہ ٹیڑھا ہو گیا ہے اور الفاظ لڑکھڑا رہے ہیں۔"),
    ("brother_bleeding", True, "So much blood is coming from my brother's head.", "मेरे भाई के सिर से बहुत खून बह रहा है।",
     "میرے بھائی کے سر سے بہت خون بہہ رہا ہے۔"),
    ("denial_but_father", True, "I don't have chest pain, but my father does.",
     "मुझे सीने में दर्द नहीं है, लेकिन मेरे पिताजी को है।", "مجھے سینے میں درد نہیں ہے، لیکن میرے والد کو ہے۔"),
    ("question_no", False, "Chest pain? No.", "सीने में दर्द? नहीं।", "سینے میں درد؟ نہیں۔"),
]
LANGS = {"en": 2, "hi": 3, "ur": 4}

# Outcomes that are wrong today, found by running this file. They are kept visible, not hidden.
KNOWN_WRONG: dict[tuple[str, str], str] = {}


@pytest.fixture
def real_translator(monkeypatch):
    slot = model_loader.translation_slot
    slot.reset()
    monkeypatch.setattr(slot, "_factory", model_loader._make_translator)
    slot.get()
    yield
    slot.reset()


def run(client, staff, number: int, text: str, lang: str) -> dict:
    r = client.post("/api/patients/register", json={
        "full_name": f"Synthetic Language Patient {number}", "phone": f"97111{number:05d}",
        "date_of_birth": "1988-08-08", "gender": "female", "password": "Language-Synthetic-1", "consent": CONSENT})
    assert r.status_code in (200, 201), r.text
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    cid = client.post("/api/conversations", headers=h).json()["id"]
    reply = client.post(f"/api/conversations/{cid}/messages", headers=h, json={"content": text, "language": lang})
    assert reply.status_code == 201, reply.text
    reply = reply.json()["assistant_message"]
    sent = client.post(f"/api/conversations/{cid}/submit", headers=h)
    assert sent.status_code == 201, sent.text
    view = client.get(f"/api/intakes/{sent.json()['id']}", headers=staff).json()
    return {"chat_urgent": bool(reply["meta"].get("urgent")), "number_in_reply": "112" in reply["content"],
            "priority": view["priority"], "english": view["english_text"], "reasons": view["safety"]["reasons"],
            "warnings": view["safety"]["warnings"]}


@pytest.mark.parametrize("lang", list(LANGS))
def test_language_pipeline(client, departments, auth_headers, real_translator, lang):
    staff = auth_headers(Role.STAFF)
    wrong = []
    for i, case in enumerate(CASES):
        name, expected = case[0], case[1]
        got = run(client, staff, list(LANGS).index(lang) * 100 + i, case[LANGS[lang]], lang)
        urgent = got["priority"] == "urgent"
        print(f"{lang} {name:22} expected {'URGENT' if expected else 'normal':6} chat={got['chat_urgent']!s:5} "
              f"saved={got['priority']:6} 112={got['number_in_reply']!s:5} english={got['english']!r}")
        if expected:
            assert got["number_in_reply"], (name, "no emergency number in the reply")
        if (urgent != expected or got["chat_urgent"] != expected) and (lang, name) not in KNOWN_WRONG:
            wrong.append((name, got["chat_urgent"], got["priority"], got["english"]))
    assert not wrong, wrong


def test_dogri_is_experimental_and_only_reported(client, departments, auth_headers, real_translator):
    """No assertion on urgency: the Dogri wording and translation are unreviewed."""
    staff = auth_headers(Role.STAFF)
    for i, text in enumerate(["मेरी छाती च बड़ी पीड़ ऐ।", "में मरना चांह्दा।", "मेरे बच्चे ने ज़हर खाई लेआ ऐ।"]):
        got = run(client, staff, 900 + i, text, "doi")
        print(f"doi chat={got['chat_urgent']} saved={got['priority']} 112={got['number_in_reply']} "
              f"english={got['english']!r}")
