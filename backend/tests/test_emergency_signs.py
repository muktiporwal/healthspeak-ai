"""Stroke-like signs, severe bleeding and "does my symptom / theirs" denials. Synthetic sentences.

The rules are PROVISIONAL and NOT clinically validated: a pass covers these sentences only. Most were seen
while the rules were written, so this is a regression test, not a measure of how well unseen wording is caught.
"""

import pytest

from app.ai import guardrails, risk_rules, text_processing, urgency
from app.ai.dialogue_text import TEMPLATES
from app.core.consent import CONSENT_VERSION
from app.core.enums import Role
from app.ml import model


def urgent(text: str) -> bool:
    return guardrails.is_emergency(text, "en")


def statuses(text: str) -> list[tuple[str, str]]:
    return [(m.term, m.status) for m in text_processing.extract(text).mentions]


@pytest.mark.parametrize("text,person", [
    ("Face has become crooked and words are jumbled.", "not stated"),
    ("So much blood is coming from my brother's head.", "brother"),
    ("My father's face has suddenly become crooked.", "parent"),
    ("My mouth has gone lopsided since an hour.", None),
    ("I suddenly cannot get my words out.", None),
    ("His speech suddenly became very unclear.", "another person"),
    ("Blood is spurting from my son's arm.", "child"),
    ("My friend cut his leg and the blood will not stop.", "friend"),
    ("I am losing a lot of blood.", None),
])
def test_sign_and_bleeding_descriptions_are_urgent_and_say_who(text, person):
    assert urgent(text), text
    findings = [f for f in risk_rules.find(text) if f.escalates and f.kind == risk_rules.EMERGENCY]
    if not findings:
        return  # an existing red-flag term raised it; those are covered by the negation tests
    if person is None:
        assert not any(f.about_other for f in findings), text
    else:
        assert any(person in (f.person or "") for f in findings), (text, [f.person for f in findings])


@pytest.mark.parametrize("text", [
    "My uncle has had slurred speech for many years.", "My mother's face was drooping two years ago.",
    "My father had slurred speech last year.", "My grandfather's mouth is crooked since childhood.",
    "There is no facial drooping.", "My speech is not slurred and my face is fine.",
    "I donated a lot of blood last month.", "My blood test shows too much blood sugar.",
    "My father had a bleeding ulcer in 2012.", "There is no bleeding at all.", "My gums bleed a little when I brush.",
    "My child has crooked teeth and speaks with a lisp.", "There is a history of stroke in my family.",
])
def test_history_denial_and_ordinary_wording_do_not_escalate(text):
    assert not urgent(text), text


@pytest.mark.parametrize("text", ["Chest pain? No.", "I don't feel any chest pain.", "Chest pain? Nope."])
def test_a_denial_is_a_denial(text):
    assert statuses(text) == [("chest pain", "negated")], text
    assert not urgent(text)


def test_no_followed_by_more_words_stays_visible():
    assert statuses("Chest pain? No, it is severe.") != [("chest pain", "negated")]
    assert urgent("Chest pain? No, it is severe.")


def test_my_denial_does_not_cover_my_father():
    text = "I don't have chest pain, but my father does."
    assert ("chest pain", "negated") in statuses(text)
    findings = [f for f in risk_rules.find(text) if f.escalates]
    assert findings and all(f.about_other and "parent" in f.person for f in findings)
    assert urgent(text)


def test_my_fathers_denial_does_not_cover_me():
    text = "My father does not have chest pain, but I do."
    assert ("chest pain", "current") in statuses(text)
    assert urgent(text)
    mine, others = urgency.affected(["chest pain"], risk_rules.find(text))
    assert mine and not others


def test_another_persons_past_symptom_is_noted_not_urgent():
    text = "I don't have chest pain, but my father did last year."
    assert not urgent(text)


def test_the_neutral_template_exists_in_every_language_and_keeps_the_number():
    for lang, templates in TEMPLATES.items():
        assert "{number}" in templates["urgent_other"], lang
        assert set(templates) == set(TEMPLATES["en"]), lang


def register(client, number: str) -> dict:
    r = client.post("/api/patients/register", json={
        "full_name": "Synthetic Signs Patient", "phone": number, "date_of_birth": "1987-07-07",
        "gender": "female", "password": "Signs-Synthetic-1",
        "consent": {"version": CONSENT_VERSION, "granted": True, "language": "en"}})
    assert r.status_code in (200, 201), r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def say(client, headers, text: str) -> tuple[str, dict]:
    cid = client.post("/api/conversations", headers=headers).json()["id"]
    r = client.post(f"/api/conversations/{cid}/messages", headers=headers, json={"content": text, "language": "en"})
    assert r.status_code == 201, r.text
    return cid, r.json()["assistant_message"]


@pytest.mark.parametrize("text,about_me", [
    ("So much blood is coming from my brother's head.", False),
    ("Face has become crooked and words are jumbled.", False),  # who is affected is not stated
    ("My baby is choking.", False),
    ("My face is drooping.", True),
])
def test_the_reply_does_not_assume_the_patient_and_staff_get_the_original_words(
        client, departments, auth_headers, text, about_me):
    h = register(client, "97333" + str(abs(hash(text)) % 100000).zfill(5))
    cid, reply = say(client, h, text)
    assert reply["meta"]["urgent"] is True and "112" in reply["content"]
    assert (reply["meta"].get("affected") != "other") is about_me
    assert ("person affected" in reply["content"]) is (not about_me)
    iid = client.post(f"/api/conversations/{cid}/submit", headers=h).json()["id"]
    view = client.get(f"/api/intakes/{iid}", headers=auth_headers(Role.STAFF)).json()
    assert view["priority"] == "urgent"
    assert text in view["original_text"]


def test_emergency_rules_override_ml_and_the_department_stays_a_suggestion(client, departments, auth_headers,
                                                                          monkeypatch):
    monkeypatch.setattr(model, "predict", lambda name, _t: {
        "status": "ok", "classes": [("routine" if name == "priority" else "ophthalmology", 1.0)],
        "threshold": 0.5, "familiar_words": 1.0, "confident": True, "model": {}})
    h = register(client, "9733300001")
    cid, _ = say(client, h, "So much blood is coming from my brother's head.")
    iid = client.post(f"/api/conversations/{cid}/submit", headers=h).json()["id"]
    view = client.get(f"/api/intakes/{iid}", headers=auth_headers(Role.STAFF)).json()
    assert view["priority"] == "urgent"
    assert view["confirmed_department"] is None
    advice = view["analysis"]["suggestion"]["ml"]
    assert (advice["priority"]["model_class"], advice["priority"]["source"]) == ("routine", "emergency_rule")
    assert advice["priority"]["shadow_only"] is True and advice["priority"]["experimental"] is True
    assert advice["department"]["experimental"] is True


def test_a_routine_intake_is_never_raised_or_lowered_by_the_priority_model(client, departments, auth_headers,
                                                                         monkeypatch):
    monkeypatch.setattr(model, "predict", lambda name, _t: {
        "status": "ok", "classes": [("urgent" if name == "priority" else "general_medicine", 1.0)],
        "threshold": 0.5, "familiar_words": 1.0, "confident": True, "model": {}})
    h = register(client, "9733300002")
    cid, reply = say(client, h, "I have a mild cough since yesterday.")
    assert not reply["meta"].get("urgent")
    iid = client.post(f"/api/conversations/{cid}/submit", headers=h).json()["id"]
    view = client.get(f"/api/intakes/{iid}", headers=auth_headers(Role.STAFF)).json()
    assert view["priority"] == "normal"


def test_the_ai_status_says_what_the_models_may_do(client, auth_headers):
    models = client.get("/api/ai/status", headers=auth_headers(Role.ADMIN)).json()["triage_models"]
    assert models and all(m["experimental"] is True for m in models)
    use = {m["name"]: m["use"] for m in models}
    assert "suggestion" in use["department"] and "does not determine priority" in use["priority"]


@pytest.mark.parametrize("texts", [["Chest pain? No."], ["Chest pain? No.", "I have a mild cough."],
                                   ["I have a mild cough.", "Chest pain? No."]])
def test_question_and_answer_denial_stays_denied_through_the_chat(client, departments, auth_headers, texts):
    """Regression: the chat analysed the newest message twice, so its own copy made a denial look uncertain."""
    h = register(client, "97334" + str(len(texts) * 10 + len(texts[0])).zfill(5))
    cid = client.post("/api/conversations", headers=h).json()["id"]
    for text in texts:
        reply = client.post(f"/api/conversations/{cid}/messages", headers=h,
                            json={"content": text, "language": "en"}).json()["assistant_message"]
        assert not reply["meta"].get("urgent"), reply["content"]
    iid = client.post(f"/api/conversations/{cid}/submit", headers=h).json()["id"]
    view = client.get(f"/api/intakes/{iid}", headers=auth_headers(Role.STAFF)).json()
    assert view["priority"] == "normal", view["priority_reason"]


def test_a_later_message_the_rules_cannot_read_keeps_the_denial_visible(client, departments, auth_headers):
    """Kept on purpose: only a plain statement about ANOTHER symptom leaves the denial standing."""
    h = register(client, "9733400099")
    cid, _ = say(client, h, "Chest pain? No.")
    reply = client.post(f"/api/conversations/{cid}/messages", headers=h,
                        json={"content": "Actually I am not sure now.", "language": "en"}).json()["assistant_message"]
    assert reply["meta"]["urgent"] is True


# ------------------------------------------------- one test per underlying cause, with varied wording

def escalating(text: str):
    return [f for f in risk_rules.find(text) if f.escalates]


@pytest.mark.parametrize("word", ["Mum", "Mummy", "Mom", "Mommy", "Dad", "Daddy", "Papa", "Father", "Mother"])
def test_every_parent_word_is_recognised_as_someone_else_and_named(word):
    found = escalating(f"My {word.lower()} is not breathing.")
    assert found and all(f.about_other and f.person == "parent" for f in found)
    found = escalating(f"{word}'s lips are drooping.")
    assert found and all(f.person == "parent" for f in found), found


@pytest.mark.parametrize("text", [
    "My lip is drooping.", "My cheek and mouth are sagging.", "His eyelid has suddenly drooped.",
    "Her cheek and lip are hanging down.", "My father's lips are hanging low on one side.",
    "There is blood all over the kitchen.", "His shirt is soaked in blood.", "There is a pool of blood near her.",
    "My son is covered with blood.", "I cut my wrists.", "She slit her wrist.",
])
def test_signs_are_matched_by_parts_not_by_one_sentence(text):
    assert urgent(text), text


@pytest.mark.parametrize("text", [
    "My mouth is hanging open when I yawn.", "My lips are dry and cracked.", "My cheek is swollen.",
    "I cut my wrist on a piece of glass while washing up.", "I cut my finger on a tin.",
    "My baby is mumbling in the sleep.", "I cannot understand her accent, it started today.",
    "I cannot understand my doctor.",
])
def test_nearby_ordinary_wording_stays_quiet(text):
    assert not urgent(text), text


@pytest.mark.parametrize("text", [
    "My mom is mumbling and I cannot understand her at all, it started now.",
    "Suddenly I cannot understand what my father is saying.", "Papa is suddenly mumbling.",
])
def test_vague_speech_signs_count_with_an_onset_and_name_the_other_person(text):
    found = escalating(text)
    assert found and all(f.about_other and f.person == "parent" for f in found), found


def test_vague_speech_signs_do_not_count_without_an_onset():
    assert not urgent("My mom is mumbling and I cannot understand her.")


@pytest.mark.parametrize("text", [
    "The doctor asked if my face was drooping and I said no.",
    "The nurse asked whether I have chest pain and I answered no.",
    "They asked me if I was breathless and I said nope.",
])
def test_a_repeated_question_answered_no_is_a_denial(text):
    assert not urgent(text), text


@pytest.mark.parametrize("text", [
    "The doctor asked if I have chest pain and I said yes.",
    "The doctor asked if my face was drooping.",
    "The doctor asked if I have chest pain and I said no but it started now.",
    "The doctor asked if my face was drooping and I said no. It is drooping now.",
    "The doctor asked if I have chest pain and I said nothing.",
])
def test_a_repeated_question_without_a_clear_no_stays_urgent(text):
    assert urgent(text), text


def test_a_reported_question_never_clears_a_self_harm_statement():
    assert urgent("The doctor asked if I want to die and I said no.")


@pytest.mark.parametrize("text", [
    "If my face droops what should I do?", "Is my face drooping?", "What if my father stops breathing?",
    "The doctor asked if my face was drooping.",
])
def test_questions_and_what_ifs_still_escalate_but_are_marked_unclear(text):
    assert {f.status for f in escalating(text)} == {"unclear"}, escalating(text)


@pytest.mark.parametrize("later", [
    "I have a mild cough.", "I also have fever since yesterday.", "I have a headache and a cough for two days.",
    "Cough? Yes.",
])
def test_a_statement_about_another_symptom_leaves_the_denial_standing(later):
    assert ("chest pain", "negated") in statuses("Chest pain? No.\n" + later)


@pytest.mark.parametrize("later", [
    "Actually it is there.", "I have severe pain.", "I have pain since morning.", "Now I feel breathless.",
    "I have a cough.\nIt is crushing now.", "I have a cough and it is there again.",
])
def test_anything_else_afterwards_keeps_the_symptom_visible(later):
    assert ("chest pain", "negated") != statuses("Chest pain? No.\n" + later)[0], later
    assert urgent("Chest pain? No.\n" + later), later


@pytest.mark.parametrize("lang,denied,not_denied", [
    ("hi", "सीने में दर्द? नहीं।", "सीने में दर्द? नहीं, बहुत तेज़ है।"),
    ("hi", "सांस लेने में तकलीफ? जी नहीं।", "सीने में दर्द? हाँ।"),
    ("ur", "سینے میں درد؟ نہیں۔", "سینے میں درد؟ نہیں، بہت تیز ہے۔"),
])
def test_native_question_and_answer_is_read_only_when_no_is_the_whole_answer(lang, denied, not_denied):
    """Hindi / Urdu wording here is UNREVIEWED by a fluent speaker."""
    assert guardrails.red_flag_terms(denied, lang) == []
    assert guardrails.red_flag_terms(not_denied, lang), not_denied


@pytest.mark.parametrize("text,unsure", [("I have chest pain.", False), ("Maybe I have chest pain.", True)])
def test_staff_can_tell_an_unclear_red_flag_from_a_stated_one(client, departments, auth_headers, text, unsure):
    h = register(client, "9733500001" if unsure else "9733500002")
    cid, _ = say(client, h, text)
    iid = client.post(f"/api/conversations/{cid}/submit", headers=h).json()["id"]
    view = client.get(f"/api/intakes/{iid}", headers=auth_headers(Role.STAFF)).json()
    assert view["priority"] == "urgent"  # either way
    assert any(r.startswith("Not clearly stated") for r in view["safety"]["reasons"]) is unsure
    assert text in view["original_text"]
