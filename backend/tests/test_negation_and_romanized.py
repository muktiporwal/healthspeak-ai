"""Regression tests: a negated MEDICINE must not negate a symptom, and Latin-script
Hindi/Urdu must raise a translation warning. Synthetic text only; no database."""

import pytest

from app.ai import translation_checks
from app.ai.department_classification import Rule, suggest
from app.ai.text_processing import extract

pytestmark = pytest.mark.no_db


def statuses(text):
    return {(m.term, m.status) for m in extract(text).mentions}


@pytest.mark.parametrize("text", [
    "I have not taken azithromycin, the cough has been for three days.",
    "I haven't taken ibuprofen, my back hurts.",
    "I did not take the tablet and I have a headache.",
    "I never started the syrup, cough is bad.",
])
def test_negated_medicine_does_not_negate_the_symptom(text):
    assert all(s == "current" for _, s in statuses(text)), statuses(text)
    assert statuses(text)


@pytest.mark.parametrize("text,expected", [
    ("I do not have fever.", {("fever", "negated")}),
    ("No fever, no cough.", {("fever", "negated"), ("cough", "negated")}),
    ("I don't have a fever, but I have a headache.", {("fever", "negated"), ("headache", "current")}),
])
def test_real_negation_still_works(text, expected):
    assert statuses(text) == expected


def test_romanized_hindi_is_flagged():
    warnings = translation_checks.check("Main Dolo 650 le raha hoon, bukhar nahi hai.", "The main is Dolo 650.")
    assert translation_checks.ROMANIZED_WARNING in warnings


@pytest.mark.parametrize("original", ["मुझे बुखार है", "مجھے بخار ہے", "मुझे fever है", "ok"])
def test_native_script_is_not_flagged(original):
    assert not translation_checks.is_romanized(original)


# ---------- how far a negation reaches ----------

def _sets(text):
    ex = extract(text)
    return tuple({m.term for m in bucket} for bucket in (ex.reported, ex.denied, ex.historical, ex.third_party))


# (text, reported now, denied, past, another person)
SCOPE_CASES = [
    # a negation stops at "just" / "only" / "because of" / "due to" / "except"
    ("I have no fever, just chest pain.", {"chest pain"}, {"fever"}, set(), set()),
    ("I do not have a cough, only chest pain.", {"chest pain"}, {"cough"}, set(), set()),
    ("I don't have a fever, just a cough.", {"cough"}, {"fever"}, set(), set()),
    ("I do not have chest pain, only a headache.", {"headache"}, {"chest pain"}, set(), set()),
    ("There is no dizziness, only a mild headache.", {"headache"}, {"dizziness"}, set(), set()),
    ("I am not sleeping because of chest pain.", {"chest pain"}, set(), set(), set()),
    ("It is not a fever, it is because of my cough.", {"cough"}, {"fever"}, set(), set()),
    ("No fever, but due to cough I am awake.", {"cough"}, {"fever"}, set(), set()),
    ("No complaints except headache.", {"headache"}, set(), set(), set()),
    ("It is not only fever but also cough.", {"fever", "cough"}, set(), set(), set()),
    # "not <activity / being well>" does not deny the symptom that follows
    ("I could not sleep, chest pain all night.", {"chest pain"}, set(), set(), set()),
    ("I am not able to sleep with this back pain.", {"back pain"}, set(), set(), set()),
    ("I am not feeling well, chest pain since morning.", {"chest pain"}, set(), set(), set()),
    ("I don't feel well, chest pain since morning.", {"chest pain"}, set(), set(), set()),
    ("I do not feel good, cough and fever.", {"cough", "fever"}, set(), set(), set()),
    ("There is no relief from the headache.", {"headache"}, set(), set(), set()),
    # a "no" that is part of a symptom's own name
    ("No appetite and chest pain.", {"loss of appetite", "chest pain"}, set(), set(), set()),
    ("I have no energy and a cough.", {"tiredness", "cough"}, set(), set(), set()),
    # a new statement ends the negation
    ("I don't have a fever and my chest hurts.", {"chest pain"}, {"fever"}, set(), set()),
    ("No fever, there is chest pain.", {"chest pain"}, {"fever"}, set(), set()),
    # negation said after the symptom
    ("Chest pain is not there.", set(), {"chest pain"}, set(), set()),
    ("Fever no, cough yes.", {"cough"}, {"fever"}, set(), set()),
    ("Fever yes, cough no.", {"fever"}, {"cough"}, set(), set()),
    ("I have fever. Cough is not there.", {"fever"}, {"cough"}, set(), set()),
    # ... but never when the sentence goes on to qualify it, or "no" is only a tag question
    ("Chest pain is not there when I rest but comes when I walk.", {"chest pain"}, set(), set(), set()),
    ("Chest pain is not there, but it comes at night.", {"chest pain"}, set(), set(), set()),
    ("I have chest pain, no?", {"chest pain"}, set(), set(), set()),
    ("I have chest pain no.", {"chest pain"}, set(), set(), set()),
    # past and other people
    ("I had a fever last week, but now I am fine.", set(), set(), {"fever"}, set()),
    ("I had a fever, it is gone now.", set(), set(), {"fever"}, set()),
    ("The cough is not gone.", {"cough"}, set(), set(), set()),
    # a "but" may mean it comes back: stays reported (staff see it) rather than being filed as past
    ("The pain is gone, but it comes back at night.", {"pain (location not stated)"}, set(), set(), set()),
    ("The swelling is now gone.", set(), set(), {"swelling"}, set()),
    ("The feeling is gone, my hand is numb.", {"numbness"}, set(), set(), set()),
    ("I have no strength and feel dizzy.", {"dizziness"}, set(), set(), set()),
    ("I never had such chest pain before.", {"chest pain"}, set(), set(), set()),
    ("My mother has a cough, but I do not.", set(), set(), set(), {"cough"}),
    ("Mum has a cough.", set(), set(), set(), {"cough"}),
    ("Our daughter has a fever.", set(), set(), set(), {"fever"}),
    ("My mum has a cough and I have a fever.", {"fever"}, set(), set(), {"cough"}),
    ("Mum, I have a fever.", {"fever"}, set(), set(), set()),
    # real denials must stay denied
    ("I have no fever, cough or vomiting.", set(), {"fever", "cough", "vomiting"}, set(), set()),
    ("No cough or cold, but I have a fever.", {"fever"}, {"cough"}, set(), set()),
    ("I am not having any chest pain.", set(), {"chest pain"}, set(), set()),
    ("I just don't have a fever.", set(), {"fever"}, set(), set()),
    ("I have no trouble sleeping.", set(), {"sleep problem"}, set(), set()),
    ("I have no difficulty breathing.", set(), {"breathing difficulty"}, set(), set()),
    ("No loss of appetite.", set(), {"loss of appetite"}, set(), set()),
    ("I am not well, no chest pain.", set(), {"chest pain"}, set(), set()),
]


@pytest.mark.parametrize("text,reported,denied,past,other", SCOPE_CASES, ids=[c[0] for c in SCOPE_CASES])
def test_negation_scope_and_context(text, reported, denied, past, other):
    assert _sets(text) == (reported, denied, past, other)


# The urgency RULE is unchanged; it must simply see the symptom the patient has.
ATTENTION = [Rule("a", "attention", "chest pain", 1, None, None, None)]


@pytest.mark.parametrize("text,flagged", [
    ("I have no fever, just chest pain.", True),
    ("I do not have a cough, only chest pain.", True),
    ("I am not sleeping because of chest pain.", True),
    ("I could not sleep, chest pain all night.", True),
    ("No appetite and chest pain.", True),
    ("I do not have chest pain.", False),
    ("I have no chest pain, only a headache.", False),
    ("Chest pain is not there.", False),
])
def test_attention_rule_sees_the_symptom_the_patient_has(text, flagged):
    assert bool(suggest(text, ATTENTION, None).attention) is flagged


# ---------- unclear wording keeps the symptom and asks staff to check ----------

UNCLEAR = [
    # (text, symptom) - each was once removed as denied, past or another person's
    ("Chest pain is not there. Only when walking.", "chest pain"),
    ("Chest pain is not there; it comes at night.", "chest pain"),
    ("Chest pain no, it is very bad.", "chest pain"),
    ("Breathlessness is absent. It returns at night.", "breathing difficulty"),
    ("The chest pain is gone. It came back again.", "chest pain"),
    ("Since dad had chest pain, I too have it.", "chest pain"),
    # same families
    ("Chest pain is not there.\nOnly at night.", "chest pain"),
    ("The chest pain went away. Now it is coming back.", "chest pain"),
    ("My mother has a cough. I have it too.", "cough"),
    ("Dad had chest pain and so do I.", "chest pain"),
    ("Chest pain no, not always.", "chest pain"),
    # a "no" carried across a comma without "or"/"nor" may or may not cover the second symptom
    ("No fever, chest pain.", "chest pain"),
    ("No, chest pain.", "chest pain"),
    ("I don't have fever, chest pain is there.", "chest pain"),
    # "no"/"never" that is not a denial
    ("No doubt it is chest pain.", "chest pain"),
    ("I have no idea why I have chest pain.", "chest pain"),
    ("I have never had chest pain like this.", "chest pain"),
]


@pytest.mark.parametrize("text,term", UNCLEAR, ids=[c[0] for c in UNCLEAR])
def test_unclear_wording_keeps_the_symptom(text, term):
    ex = extract(text)
    assert term in {m.term for m in ex.reported}, [(m.term, m.status) for m in ex.mentions]
    s = suggest(text, [Rule("a", "attention", m, 1, None, None, None) for m in (term,)
                       if term in ("chest pain", "cough")] or
                [Rule("a", "attention", "breathlessness", 1, None, None, None)], None)
    assert s.attention, "the attention rule must still fire"


@pytest.mark.parametrize("text", [
    "Chest pain is not there. Only when walking.",
    "The chest pain is gone. It came back again.",
    "Since dad had chest pain, I too have it.",
    "No fever, chest pain.",
])
def test_unclear_wording_is_flagged_for_staff(text):
    ex = extract(text)
    mention = next(m for m in ex.mentions if m.term == "chest pain")
    assert mention.status == "uncertain" and mention.review_required
    assert any("unclear" in r for r in ex.review_reasons), ex.review_reasons


@pytest.mark.parametrize("text,term,status", [
    ("Chest pain is not there.", "chest pain", "negated"),
    ("Cough no.", "cough", "negated"),
    ("Fever no, cough yes.", "fever", "negated"),
    ("My chest pain is gone now.", "chest pain", "historical"),
    ("Dad had chest pain.", "chest pain", "third_party"),
    ("My mother has a cough, but I do not.", "cough", "third_party"),
    ("I have no fever, cough or vomiting.", "cough", "negated"),
    ("No fever, cough, or sore throat.", "sore throat", "negated"),
    ("No, I do not have chest pain.", "chest pain", "negated"),
])
def test_clear_wording_still_decides(text, term, status):
    assert (term, status) in statuses(text), statuses(text)
