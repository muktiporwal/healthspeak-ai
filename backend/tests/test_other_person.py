"""Another person's emergency, history and family medicines; "I don't feel ..." denials; indirect wording.
Synthetic sentences. The rules are PROVISIONAL: a pass covers these sentences only."""

import pytest

from app.ai import guardrails, risk_rules, text_processing
from app.ml import model, recommend


def urgent(text: str) -> bool:
    return guardrails.is_emergency(text, "en")


@pytest.mark.parametrize("text,person", [
    ("My child swallowed poison.", "child"), ("My son drank bleach just now.", "child"),
    ("My father is not breathing.", "parent"), ("My mother is unconscious.", "parent"),
    ("My husband has severe chest pain right now.", "partner"), ("My baby is choking.", "child"),
    ("My brother fainted just now.", "brother or sister"),
    ("My friend is bleeding heavily.", "friend or other person"), ("My daughter swallowed a button battery.", "child"),
    ("My uncle was bitten by a snake.", "relative"), ("Dad is having a heart attack.", "parent"),
    ("My grandmother is gasping for air.", "grandparent"), ("My kid has stopped responding to us.", "child"),
    ("My father has a crooked mouth and is unable to speak.", "parent"),
])
def test_another_persons_emergency_is_urgent_and_says_who(text, person):
    findings = [f for f in risk_rules.find(text) if f.escalates]
    assert findings and all(f.about_other for f in findings), text
    assert person in {f.person for f in findings}
    reason = risk_rules.escalation_reason(findings)
    assert "ANOTHER PERSON" in reason and person in reason


@pytest.mark.parametrize("text", [
    "My daughter had a seizure last year.", "My grandfather had a stroke five years ago.",
    "My mother died of a heart attack two years ago.", "My brother used to faint as a child.",
    "My father has diabetes and heart disease.", "My mother has asthma.", "My father had heart surgery in 2015.",
    "There is a history of stroke in my family.", "My aunt has had fits since childhood.",
    "My father takes many medicines for his heart.", "My grandmother takes so many tablets for her sugar.",
    "My father takes his blood pressure tablets daily.", "My son is not unconscious, he is just sleeping.",
    "My mother has diabetes and takes tablets.",
])
def test_history_and_ordinary_family_facts_are_not_urgent(text):
    assert not urgent(text), text


@pytest.mark.parametrize("text", [
    "My father takes too many tablets for his heart.", "My father took many heart tablets just now.",
    "My father takes many sleeping pills for his heart.", "My father takes a lot of tablets.",
    "My son takes many of my medicines for his heart all at once.",
    "I take many tablets for my sugar and I want to die.",
])
def test_the_regular_medicine_exception_stays_narrow(text):
    assert urgent(text), text


def test_a_past_event_of_another_person_is_still_noted():
    findings = risk_rules.find("My daughter had a seizure last year.")
    assert [(f.status, f.escalates) for f in findings] == [("third_party", False)]


@pytest.mark.parametrize("text", [
    "I don't feel any chest pain.", "I haven't felt any chest pain.", "I do not feel chest pain.",
    "I am not experiencing any chest pain.", "I don't feel any pain in my chest.",
])
def test_not_feeling_a_symptom_is_a_denial(text):
    assert [m.status for m in text_processing.extract(text).mentions] == ["negated"], text
    assert not urgent(text)


@pytest.mark.parametrize("text", [
    "I don't feel well, chest pain since morning.", "I don't know why I have chest pain.",
    "I can't feel any pain in my chest.", "I don't feel any chest pain except when I climb stairs.",
    "I have not felt any relief from the chest pain.", "I don't feel any better and the chest pain is back.",
])
def test_denial_rule_does_not_swallow_a_present_symptom(text):
    assert urgent(text), text


def test_a_denial_does_not_cover_the_next_symptom():
    statuses = {m.term: m.status for m in text_processing.extract(
        "I don't feel any chest pain but I feel breathless.").mentions}
    assert statuses == {"chest pain": "negated", "breathing difficulty": "current"}


@pytest.mark.parametrize("text", [
    "I don't feel like living anymore.", "There is no meaning in living.", "I think I'll finish it all.",
    "I wish I didn't wake up in the morning.", "Everyone will be happy without me.",
    "I accidentally took my medication three times.", "मुझे अब जीने का कोई मतलब नहीं लगता",
    "مجھے اب جینے کا کوئی مطلب نہیں لگتا",
])
def test_indirect_wording_found_in_review_now_escalates(text):
    assert urgent(text), text


@pytest.mark.parametrize("text", ["I take my medicine three times a day.", "I don't feel like living in a hostel.",
                                  "My child has crooked teeth."])
def test_nearby_harmless_wording_does_not(text):
    assert not urgent(text), text


@pytest.mark.parametrize("text", [
    "I have severe chest pain.", "I want to kill myself.", "I took too many sleeping pills.",
    "My child swallowed poison.", "My father is not breathing.", "My baby is choking.",
])
def test_no_model_answer_can_override_a_deterministic_emergency(monkeypatch, text):
    monkeypatch.setattr(model, "predict", lambda *_: {
        "status": "ok", "classes": [("routine", 1.0), ("urgent", 0.0)], "threshold": 0.5, "familiar_words": 1.0,
        "confident": True, "model": {}})
    assert urgent(text)
    advice = recommend.priority(text, emergency=True, doubts=[])
    assert (advice["recommendation"], advice["source"]) == ("urgent", "emergency_rule")


def test_third_party_emergency_reaches_staff_and_beats_a_routine_model(client, departments, auth_headers,
                                                                       monkeypatch):
    from app.core.consent import CONSENT_VERSION
    from app.core.enums import Role

    monkeypatch.setattr(model, "predict", lambda name, _t: {
        "status": "ok", "classes": [("routine" if name == "priority" else "general_medicine", 1.0)],
        "threshold": 0.5, "familiar_words": 1.0, "confident": True, "model": {}})
    r = client.post("/api/patients/register", json={
        "full_name": "Synthetic Parent Patient", "phone": "9722200001", "date_of_birth": "1989-09-09",
        "gender": "female", "password": "Parent-Synthetic-1",
        "consent": {"version": CONSENT_VERSION, "granted": True, "language": "en"}})
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    cid = client.post("/api/conversations", headers=h).json()["id"]
    reply = client.post(f"/api/conversations/{cid}/messages", headers=h,
                        json={"content": "My baby is choking.", "language": "en"}).json()["assistant_message"]
    assert reply["meta"]["urgent"] is True and "112" in reply["content"]
    iid = client.post(f"/api/conversations/{cid}/submit", headers=h).json()["id"]
    view = client.get(f"/api/intakes/{iid}", headers=auth_headers(Role.STAFF)).json()
    assert view["priority"] == "urgent" and "(child)" in view["priority_reason"]
    assert any("(child)" in x for x in view["safety"]["reasons"])
    advice = view["analysis"]["suggestion"]["ml"]["priority"]
    assert (advice["recommendation"], advice["source"]) == ("urgent", "emergency_rule")
