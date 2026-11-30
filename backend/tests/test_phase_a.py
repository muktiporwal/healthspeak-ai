"""Phase A quick fixes (synthetic data only):

1. New mobile numbers must be a valid Indian number: 10 digits starting 6-9, or +91 and the same 10 digits.
   Numbers that are already stored keep working for login and password reset.
2. An emergency message gives emergency guidance first, never asks a question, names a PRELIMINARY department
   (also when two departments tie), is saved as Urgent, and urgent intakes come first for staff.
"""

import pytest

from app.ai.dialogue_text import DEPARTMENT_NAMES, TEMPLATES
from app.core.consent import CONSENT_VERSION
from app.core.enums import Role
from app.core.security import normalize_indian_mobile
from app.database.models import IntakeRecord, User
from app.services import user_service
from tests.conftest import TEST_PASSWORD

CONSENT = {"version": CONSENT_VERSION, "granted": True, "language": "en"}

# ---------- phone numbers ----------

VALID = [
    ("9876543210", "+919876543210"), ("6000000000", "+916000000000"), ("7123456789", "+917123456789"),
    ("8999999999", "+918999999999"), ("+919876543210", "+919876543210"), ("+91 98765 43210", "+919876543210"),
    ("+91-98765-43210", "+919876543210"), ("98765 43210", "+919876543210"), ("98765-43210", "+919876543210"),
    ("  9876543210  ", "+919876543210"),
]
INVALID = [
    "", "   ", "5876543210", "0876543210", "1234567890",  # first digit not 6-9
    "987654321", "98765432", "98765432100", "+91987654321", "+9198765432100",  # too short / too long
    "919876543210", "09876543210", "00919876543210", "0919876543210",  # prefix without '+91'
    "+14155550100", "+447911123456", "+971501234567", "+92 3001234567", "+91+9876543210",  # other country codes
    "98765abcde", "abcdefghij", "98765 4321a", "98765.43210", "(98765)43210", "98765/43210", "98765\t43210",
    "+91 (98765) 43210", "٩٨٧٦٥٤٣٢١٠", "९८७६५४३२१०",  # non-ASCII digits are not accepted
    "9876543210; DROP TABLE users", "9876543210 ", "+91",
]


@pytest.mark.parametrize("raw,canonical", VALID)
def test_valid_indian_numbers_become_one_canonical_form(raw, canonical):
    assert normalize_indian_mobile(raw) == canonical


@pytest.mark.parametrize("raw", [v for v in INVALID if v not in ("9876543210 ",)])
def test_invalid_numbers_are_refused(raw):
    assert normalize_indian_mobile(raw) is None


def _register(client, phone, **over):
    body = {"full_name": "Synthetic Phone Check", "phone": phone, "date_of_birth": "1991-01-01", "gender": "other",
            "password": "Phone-Check-Synthetic-1", "consent": CONSENT, **over}
    return client.post("/api/patients/register", json=body)


def test_signup_accepts_both_formats_and_stores_the_same_number(client, db):
    assert _register(client, "9876543210", email="a@example.com").status_code == 201
    # the same number written the other way is the same account
    again = _register(client, "+91 98765 43210", email="b@example.com")
    assert again.status_code == 409
    assert db.query(User).filter(User.phone == "+919876543210").count() == 1


@pytest.mark.parametrize("bad", ["98765432", "98765432100", "5876543210", "+14155550100", "abcdefghij",
                                 "919876543210", "98765 4321a", "9876543210;"])
def test_signup_refuses_bad_numbers_and_creates_nothing(client, db, bad):
    r = _register(client, bad)
    assert r.status_code == 422 and "10-digit" in r.text
    assert db.query(User).count() == 0


def test_signup_without_phone_is_still_refused(client):
    assert client.post("/api/patients/register", json={
        "full_name": "No Phone", "date_of_birth": "1991-01-01", "gender": "other",
        "password": "Phone-Check-Synthetic-1", "consent": CONSENT}).status_code == 422


def test_phone_change_walk_in_and_admin_creation_use_the_same_rule(client, auth_headers):
    r = _register(client, "9811200009")
    patient = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.post("/api/patients/me/phone/request", headers=patient, json={"phone": "+14155550100"}).status_code == 422
    assert client.post("/api/patients/me/phone/request", headers=patient, json={"phone": "12345"}).status_code == 422

    staff = auth_headers(Role.STAFF)
    walk_in = {"full_name": "Walk In", "date_of_birth": "1980-02-02", "gender": "male", "consent": CONSENT}
    assert client.post("/api/patients", headers=staff, json={**walk_in, "phone": "55555"}).status_code == 422
    assert client.post("/api/patients", headers=staff, json={**walk_in, "phone": "+44 7911 123456"}).status_code == 422
    ok = client.post("/api/patients", headers=staff, json={**walk_in, "phone": "98765 11111"})
    assert ok.status_code == 201 and ok.json()["phone"] == "+919876511111"
    assert client.post("/api/patients", headers=staff, json=walk_in).status_code == 201  # walk-ins may have none

    admin = auth_headers(Role.ADMIN)
    body = {"full_name": "Dr Phone", "password": TEST_PASSWORD, "role": "doctor"}
    assert client.post("/api/admin/users", headers=admin, json={**body, "phone": "+14155550100"}).status_code == 422
    made = client.post("/api/admin/users", headers=admin, json={**body, "phone": "9811122233"})
    assert made.status_code == 201 and made.json()["phone"] == "+919811122233"


def test_numbers_that_are_already_stored_still_work_for_login_and_reset(client, db, monkeypatch):
    """Existing data is never touched: an old number that the new rule would refuse can still log in."""
    legacy = user_service.create_user(db, full_name="Legacy Patient", password=TEST_PASSWORD, role=Role.PATIENT,
                                      phone="+14155550123")  # stored before the stricter rule existed
    assert legacy.phone == "+14155550123"
    r = client.post("/api/auth/login", json={"identifier": "+1 415 555 0123", "password": TEST_PASSWORD})
    assert r.status_code == 200 and r.json()["user"]["phone"] == "+14155550123"
    # and the row was not rewritten
    db.refresh(legacy)
    assert legacy.phone == "+14155550123"


def test_login_with_the_ten_digit_form_still_finds_an_existing_indian_account(client, make_user):
    make_user(Role.PATIENT, phone="9876500111")
    for ident in ("9876500111", "+91 98765 00111", "98765-00111"):
        assert client.post("/api/auth/login", json={"identifier": ident, "password": TEST_PASSWORD}).status_code == 200


# ---------- emergencies ----------

@pytest.fixture
def chat(client, departments):
    r = _register(client, "9811200001")
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    cid = client.post("/api/conversations", headers=h).json()["id"]

    def say(text, lang="en"):
        r = client.post(f"/api/conversations/{cid}/messages", headers=h, json={"content": text, "language": lang})
        assert r.status_code == 201, r.text
        return r.json()["assistant_message"]

    say.client, say.headers, say.cid = client, h, cid
    return say


def test_chest_pain_gives_guidance_first_marks_urgent_and_names_cardiology(chat):
    a = chat("I have severe chest pain")
    c = a["content"]
    assert a["meta"]["stage"] == "urgent" and a["meta"]["urgent"] is True and a["meta"]["asked"] is None
    assert c.startswith("Some of the symptoms you described can be serious")  # emergency guidance is first
    assert "nearest emergency department" in c and "112" in c
    assert "?" not in c  # nothing is asked before the patient can act
    assert a["meta"]["department"]["code"] == "cardiology" and "Cardiology" in c
    assert "preliminary" in c.lower() and "cannot diagnose" in c.lower()
    assert c.index("112") < c.index("Cardiology")  # guidance before the department


def test_tied_emergency_symptoms_name_the_closest_departments_not_nothing(chat):
    a = chat("I have severe chest pain and I cannot breathe")
    c = a["content"]
    assert a["meta"]["stage"] == "urgent" and a["meta"]["department"]["status"] == "ambiguous"
    assert "Cardiology" in c and "Pulmonology" in c  # both tied departments are named
    assert "could not narrow" not in c.lower()
    assert "Staff will decide" in c and "preliminary" in c.lower()
    assert "?" not in c and c.index("112") < c.index("Cardiology")
    assert "nearest emergency department" in c


def test_emergency_in_hindi_names_the_departments_in_hindi(chat):
    a = chat("मुझे सीने में दर्द है और सांस लेने में तकलीफ है", "hi")
    assert a["meta"]["urgent"] is True and a["meta"]["asked"] is None
    c = a["content"]
    assert "112" in c and "?" not in c
    assert DEPARTMENT_NAMES["hi"]["cardiology"] in c and DEPARTMENT_NAMES["hi"]["pulmonology"] in c
    assert c.index("112") < c.index(DEPARTMENT_NAMES["hi"]["cardiology"])


@pytest.mark.parametrize("lang", ["en", "hi", "ur", "doi"])
def test_every_language_has_the_tied_department_wording(lang):
    t = TEMPLATES[lang]["dept_urgent_tie"]
    assert "{list}" in t and "{why}" in t
    assert t.format(list="A", why="B")


def test_urgent_chat_is_saved_as_urgent_and_sorts_first_for_staff(chat, auth_headers, client):
    # an ordinary visit first, so there is something to be ahead of
    other = _register(client, "9811200002")
    oh = {"Authorization": f"Bearer {other.json()['access_token']}"}
    ocid = client.post("/api/conversations", headers=oh).json()["id"]
    client.post(f"/api/conversations/{ocid}/messages", headers=oh, json={"content": "I have a mild cough since yesterday."})
    assert client.post(f"/api/conversations/{ocid}/submit", headers=oh).status_code == 201

    chat("I have severe chest pain")
    sub = client.post(f"/api/conversations/{chat.cid}/submit", headers=chat.headers)
    assert sub.status_code == 201

    staff = auth_headers(Role.STAFF)
    items = client.get("/api/intakes", headers=staff).json()["items"]
    assert [i["priority"] for i in items] == ["urgent", "normal"]  # urgent first although it arrived later


def test_the_system_does_not_claim_to_contact_emergency_services(chat):
    c = chat("I have severe chest pain")["content"].lower()
    for claim in ("i have called", "ambulance is on", "we have notified", "emergency services have been", "i am calling"):
        assert claim not in c


def test_non_urgent_replies_are_unchanged(chat):
    a = chat("I have a mild headache since yesterday.")
    assert a["meta"]["stage"] != "urgent" and a["meta"]["urgent"] is False
    assert "nearest emergency department" not in a["content"]
