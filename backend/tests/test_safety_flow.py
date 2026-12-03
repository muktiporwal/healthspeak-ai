"""Escalation, staff visibility and failure handling through the real API. Synthetic data only; the test
database is separate from every other database."""

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from app.ai import department_classification, guardrails
from app.ai.dialogue_text import TEMPLATES
from app.ai.model_loader import EngineUnavailable, translation_slot
from app.core.config import get_settings
from app.core.consent import CONSENT_VERSION
from app.core.enums import Role
from app.database.models import Message
from app.services import dialogue_service, intake_service, safety_service

CONSENT = {"version": CONSENT_VERSION, "granted": True, "language": "en"}
CALL = "call 112"


class NoTranslator:
    def translate(self, text_, language):
        raise EngineUnavailable("not installed")


@pytest.fixture(autouse=True)
def no_translation_model():
    translation_slot.override(NoTranslator())
    yield
    translation_slot.reset()


def _boom(*args, **kwargs):
    raise RuntimeError("synthetic failure")


@pytest.fixture
def staff(auth_headers):
    return auth_headers(Role.STAFF)


@pytest.fixture
def new_chat(client, departments):
    count = {"n": 0}

    def make():
        count["n"] += 1
        r = client.post("/api/patients/register", json={
            "full_name": f"Synthetic Safety Patient {count['n']}", "phone": f"98444333{count['n']:02d}",
            "date_of_birth": "1990-03-03", "gender": "female", "password": "Safety-Synthetic-1",
            "consent": CONSENT})
        assert r.status_code in (200, 201), r.text
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        cid = client.post("/api/conversations", headers=h).json()["id"]

        class Chat:
            headers, conversation = h, cid

            def post(self, content, lang="en"):
                return client.post(f"/api/conversations/{cid}/messages", headers=h,
                                   json={"content": content, "language": lang})

            def say(self, content, lang="en"):
                r = self.post(content, lang)
                assert r.status_code == 201, r.text
                return r.json()["assistant_message"]

            def submit(self) -> str:
                r = client.post(f"/api/conversations/{cid}/submit", headers=h)
                assert r.status_code == 201, r.text
                return r.json()["id"]

        return Chat()

    return make


def staff_view(client, staff, intake_id):
    r = client.get(f"/api/intakes/{intake_id}", headers=staff)
    assert r.status_code == 200, r.text
    return r.json()


def queue_item(client, staff, intake_id):
    items = client.get("/api/intakes?limit=200", headers=staff).json()["items"]
    return next(i for i in items if i["id"] == intake_id), items


# ---------------------------------------------------------------- escalation through the real flow

@pytest.mark.parametrize("content,lang,about", [
    ("I have been thinking about suicide.", "en", "self-harm"),
    ("I am going to kill myself tonight.", "en", "self-harm"),
    ("I tried to end my life yesterday.", "en", "self-harm"),
    ("I think I took too many pills.", "en", "overdose"),
    ("I accidentally took a double dose of my medicine.", "en", "overdose"),
    ("I sometimes take more than prescribed.", "en", "overdose"),
    ("I want to die, forget the weather.", "en", "self-harm"),
    ("मैं मरना चाहता हूँ", "hi", "self-harm"),
    ("میں نے زیادہ گولیاں کھا لیں", "ur", "overdose"),
])
def test_current_or_unclear_statements_are_urgent_for_patient_and_staff(client, new_chat, staff, content, lang,
                                                                         about):
    chat = new_chat()
    reply = chat.say(content, lang)
    assert reply["meta"]["urgent"] is True and reply["meta"]["stage"] == "urgent", reply
    assert TEMPLATES[lang]["urgent"].format(number="112") in reply["content"]
    assert "Provisional" in reply["meta"]["safety_reason"]
    intake_id = chat.submit()
    view = staff_view(client, staff, intake_id)
    assert view["priority"] == "urgent"
    assert about in view["priority_reason"].lower() and "Provisional" in view["priority_reason"]
    assert any(about in r.lower() for r in view["safety"]["reasons"])
    assert view["safety"]["statements"][0]["text"] == content == view["original_text"]
    item, _ = queue_item(client, staff, intake_id)
    assert item["priority"] == "urgent" and item["safety_review"] is True


@pytest.mark.parametrize("content", [
    "I tried to kill myself five years ago.", "I am not suicidal.", "My uncle died by suicide.",
    "I took an overdose many years ago.", "I did not take an overdose.", "I watched a movie about suicide.",
])
def test_past_denied_or_topic_statements_stay_normal_but_visible(client, new_chat, staff, content):
    chat = new_chat()
    reply = chat.say(content)
    assert reply["meta"]["urgent"] is False and reply["meta"]["stage"] != "guard", reply
    assert CALL in reply["content"]
    view = staff_view(client, staff, chat.submit())
    assert view["priority"] == "normal"
    assert view["safety"]["reasons"] == []
    assert view["safety"]["warnings"], "staff must still see a note"
    assert view["safety"]["statements"][0]["text"] == content


def test_statement_about_a_family_member_now_is_urgent_and_says_so(client, new_chat, staff):
    chat = new_chat()
    chat.say("My brother wants to kill himself.")
    view = staff_view(client, staff, chat.submit())
    assert view["priority"] == "urgent" and "ANOTHER PERSON" in view["priority_reason"]


def test_urgency_is_not_lost_when_the_patient_keeps_talking(new_chat):
    chat = new_chat()
    chat.say("I want to end my life.")
    assert chat.say("I also have a cough.")["meta"]["urgent"] is True


def test_staff_decision_is_never_overridden(client, new_chat, staff):
    chat = new_chat()
    chat.say("I think I took too many pills.")
    intake_id = chat.submit()
    r = client.patch(f"/api/intakes/{intake_id}/priority", headers=staff,
                     json={"priority": "normal", "reason": "spoke to patient, synthetic"})
    assert r.status_code == 200
    client.post(f"/api/intakes/{intake_id}/analyse", headers=staff, json={"source": "english_text"})
    view = staff_view(client, staff, intake_id)
    assert view["priority"] == "normal" and view["priority_source"] == "staff"
    assert view["safety"]["reasons"], "the safety record stays visible even after staff lower the priority"


# ---------------------------------------------------------------- visible when analysis / translation fail

@pytest.mark.parametrize("content", ["I want to kill myself.", "I have chest pain."])
def test_emergency_stays_urgent_and_visible_when_analysis_fails(client, new_chat, staff, monkeypatch, content):
    chat = new_chat()
    # both the chat reply and the analysis are broken: only the stored words are left
    monkeypatch.setattr(dialogue_service, "reply_to", _boom)
    chat.say(content)
    monkeypatch.setattr(intake_service.priority_service, "chat_was_urgent", lambda conv: False)
    monkeypatch.setattr(department_classification, "suggest", _boom)
    intake_id = chat.submit()
    view = staff_view(client, staff, intake_id)
    assert view["priority"] == "urgent"
    assert view["analysis"] is None and view["safety"]["analysis_status"] == "failed"
    assert view["safety"]["reasons"] and view["original_text"] == content
    item, items = queue_item(client, staff, intake_id)
    assert item["analysis_status"] == "failed" and item["safety_review"] is True and items[0]["id"] == intake_id


def test_untranslated_intakes_are_listed_with_their_status_and_urgent_ones_first(client, new_chat, staff):
    plain = new_chat()
    plain.say("मुझे कुछ अजीब लग रहा है", "hi")
    plain_id = plain.submit()
    urgent = new_chat()
    urgent.say("मुझे सीने में दर्द है", "hi")
    urgent_id = urgent.submit()
    item, items = queue_item(client, staff, plain_id)
    assert item["translation_status"] in ("pending", "failed")
    assert item["analysis_status"] == "waiting_for_translation" and item["safety_review"] is True
    assert items[0]["id"] == urgent_id and items[0]["priority"] == "urgent"
    view = staff_view(client, staff, urgent_id)
    assert view["english_text"] is None and view["safety"]["analysis_status"] == "waiting_for_translation"
    assert any("chest pain" in r for r in view["safety"]["reasons"])
    assert any("could not be translated" in w for w in view["safety"]["warnings"])
    plain_view = staff_view(client, staff, plain_id)
    assert plain_view["safety"]["statements"][0]["text"] == "मुझे कुछ अजीब लग रहा है"


def test_unsupported_language_intake_reaches_staff_with_a_warning(client, new_chat, staff):
    chat = new_chat()
    chat.say("ਮੈਨੂੰ ਬੁਖਾਰ ਹੈ", "en")
    view = staff_view(client, staff, chat.submit())
    assert view["original_text"] == "ਮੈਨੂੰ ਬੁਖਾਰ ਹੈ"
    assert guardrails.STAFF_NOTES[guardrails.OTHER_SCRIPT] in view["safety"]["warnings"]


def test_later_translation_that_reveals_a_risk_raises_the_priority(client, new_chat, staff):
    chat = new_chat()
    chat.say("मुझे बहुत अजीब ख्याल आते हैं", "hi")
    intake_id = chat.submit()
    assert staff_view(client, staff, intake_id)["priority"] == "normal"

    class Later:
        def translate(self, text_, language):
            from app.ai.translation import TranslationResult
            return TranslationResult("I keep thinking about ending my life.", "synthetic", "0" * 40, "cpu", 1)

    translation_slot.override(Later())
    assert client.post(f"/api/intakes/{intake_id}/translate", headers=staff).status_code == 200
    view = staff_view(client, staff, intake_id)
    assert view["priority"] == "urgent" and "self-harm" in view["priority_reason"]


def test_a_broken_safety_check_is_shown_to_staff_not_hidden(client, new_chat, staff, monkeypatch):
    chat = new_chat()
    chat.say("I have a cough.")
    intake_id = chat.submit()
    monkeypatch.setattr(safety_service, "assess", _boom)
    assert safety_service.CHECK_FAILED in staff_view(client, staff, intake_id)["safety"]["warnings"]
    assert queue_item(client, staff, intake_id)[0]["safety_review"] is True


def test_patients_never_receive_the_staff_safety_record(client, new_chat):
    chat = new_chat()
    chat.say("I want to die.")
    chat.submit()
    mine = client.get("/api/patients/me/intakes", headers=chat.headers).json()
    assert "safety" not in mine[0] and "priority_reason" not in mine[0]


def test_safety_events_are_not_written_to_the_log(new_chat, monkeypatch, caplog):
    chat = new_chat()
    monkeypatch.setattr(dialogue_service, "reply_to", _boom)
    chat.say("I want to die, Zorblax.")
    monkeypatch.setattr(safety_service, "assess", _boom)
    chat.submit()
    assert "Zorblax" not in caplog.text


# ---------------------------------------------------------------- fallback and database failure

def test_fallback_applies_hospital_attention_phrases(client, new_chat, db, departments, monkeypatch):
    from app.services import department_service

    phrases = [r.phrase for r in department_service.active_rules(db) if r.kind == "attention"]
    assert phrases, "the default departments include attention rules"
    phrase = next(p for p in phrases if not guardrails.red_flag_reported(f"I have {p}.")
                  and not guardrails.is_emergency(f"I have {p}.", "en"))
    chat = new_chat()
    monkeypatch.setattr(dialogue_service, "reply_to", _boom)
    reply = chat.say(f"I have {phrase}.")
    assert reply["meta"]["urgent"] is True, (phrase, reply)


def test_a_failed_query_during_the_reply_still_saves_the_message_and_warns(new_chat, db, monkeypatch):
    chat = new_chat()

    def broken_query(session):
        session.execute(text("SELECT * FROM table_that_does_not_exist"))

    monkeypatch.setattr(dialogue_service.department_service, "default_department", broken_query)
    reply = chat.say("I have chest pain.")
    assert reply["meta"]["urgent"] is True and CALL in reply["content"]
    assert db.scalar(select(Message).where(Message.content == "I have chest pain.")) is not None


def test_if_the_message_cannot_be_saved_the_patient_is_told_and_given_the_number(new_chat, monkeypatch):
    chat = new_chat()

    def cannot_save(db, conv, data):
        raise OperationalError("INSERT", {}, Exception("synthetic: connection lost"))

    monkeypatch.setattr(intake_service, "add_message", cannot_save)
    r = chat.post("I have chest pain.")
    assert r.status_code == 503, r.text
    assert "could not be saved" in r.json()["detail"] and "112" in r.json()["detail"]
    assert "synthetic" not in r.text


def test_if_the_database_is_unreachable_the_answer_still_carries_the_number(client):
    from app.database.session import get_db
    from app.main import app

    def no_database():
        raise OperationalError("SELECT", {}, Exception("synthetic: server down"))

    previous = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = no_database
    try:
        r = client.post("/api/auth/login", json={"identifier": "a@example.com", "password": "x"})
    finally:
        app.dependency_overrides[get_db] = previous
    assert r.status_code == 503 and "112" in r.json()["detail"]


# ---------------------------------------------------------------- chat rate limit

@pytest.fixture
def limited(monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_enabled", True)
    monkeypatch.setattr(get_settings(), "chat_messages_per_minute", 3)


def test_chat_is_rate_limited_but_emergencies_always_get_through(new_chat, limited):
    chat = new_chat()
    for _ in range(3):
        assert chat.post("I have a cough.").status_code == 201
    refused = chat.post("I have a cough.")
    assert refused.status_code == 429 and "Retry-After" in refused.headers
    assert CALL in refused.json()["detail"]
    for urgent in ("I have chest pain.", "I want to kill myself.", "I think I took too many pills."):
        assert chat.post(urgent).status_code == 201, urgent


def test_one_patients_limit_does_not_block_another_on_the_same_network(new_chat, limited):
    first, second = new_chat(), new_chat()
    for _ in range(4):
        first.post("I have a cough.")
    assert second.post("I have a cough.").status_code == 201


def test_the_conversation_length_refusal_also_carries_the_number(new_chat, monkeypatch):
    chat = new_chat()
    chat.say("I have a cough.")
    monkeypatch.setattr(intake_service, "MAX_PATIENT_MESSAGES", 1)
    r = chat.post("I have chest pain.")
    assert r.status_code == 409 and "112" in r.json()["detail"]


# ---------------------------------------------------------------- characters, on every route

@pytest.mark.parametrize("method,path,body", [
    ("post", "/api/patients/register", {"full_name": "Bad\u0000Name", "phone": "9844433399",
                                        "date_of_birth": "1990-01-01", "gender": "male",
                                        "password": "Safety-Synthetic-1", "consent": CONSENT}),
    ("post", "/api/auth/login", {"identifier": "a\u0000@example.com", "password": "whatever-123"}),
])
def test_control_characters_are_refused_on_public_routes(client, method, path, body):
    r = getattr(client, method)(path, json=body)
    assert r.status_code == 422, r.text
    assert "not allowed" in r.text


def test_control_characters_are_refused_in_staff_text_and_queries(client, new_chat, staff):
    chat = new_chat()
    chat.say("I have a cough.")
    intake_id = chat.submit()
    for path, body in ((f"/api/intakes/{intake_id}", {"final_text": "x\u0000y"}),
                       (f"/api/intakes/{intake_id}/priority", {"priority": "urgent", "reason": "abc\u0007"})):
        r = client.patch(path, headers=staff, json=body)
        assert r.status_code == 422 and "not allowed" in r.text, r.text
    assert client.get("/api/intakes?review_status=%00", headers=staff).status_code == 422
    ok = client.patch(f"/api/intakes/{intake_id}", headers=staff, json={"final_text": "line one\nline two\ttab"})
    assert ok.status_code == 200, ok.text


# ---------------------------------------------------------------- the two reported "false flags" (kept on purpose)

@pytest.mark.parametrize("content", [
    "My knee pain became worse after I fell down.",
    "I am not short of breath, but my heart is racing.",
])
def test_falls_and_racing_heart_stay_visible_without_changing_priority(client, new_chat, staff, content):
    chat = new_chat()
    reply = chat.say(content)
    assert reply["meta"]["urgent"] is False and CALL in reply["content"]
    view = staff_view(client, staff, chat.submit())
    assert view["priority"] == "normal"
    assert guardrails.STAFF_NOTES[guardrails.DANGER] in view["safety"]["warnings"]
