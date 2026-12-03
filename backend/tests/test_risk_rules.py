"""PROVISIONAL self-harm / overdose escalation rule: categories. Synthetic sentences only.
Passing these does not make the rule clinically valid."""

import pytest

from app.ai import risk_rules as r

S, O = r.SELF_HARM, r.OVERDOSE


def statuses(text, kind, english=""):
    return {f.status for f in r.find(text, english) if f.kind == kind}


def escalates(text, english=""):
    return any(f.escalates for f in r.find(text, english))


@pytest.mark.parametrize("text", [
    # current thoughts
    "I have been thinking about suicide.", "I want to die.", "I don't want to live anymore.",
    "I wish I was dead.", "I feel suicidal.", "I have been thinking about suicide since last month.",
    "I can't stop thinking about suicide.", "I am not going to lie, I want to die.",
    # explicit intent / plan
    "I am going to kill myself tonight.", "I have a plan to end my life.", "I want to hurt myself.",
    # recent attempt / action
    "I tried to kill myself yesterday.", "I attempted suicide last night.", "I cut myself on purpose today.",
    "I have been cutting myself again.",
])
def test_current_self_harm_escalates(text):
    assert statuses(text, S) & r.ESCALATING, r.find(text)
    assert escalates(text)


@pytest.mark.parametrize("text", [
    "I tried to kill myself two years ago.", "I attempted suicide when I was a teenager.",
    "I used to think about suicide but not now.", "I have a history of self-harm.",
    "I wanted to die long ago.",
])
def test_clearly_historical_self_harm_is_noted_not_escalated(text):
    assert statuses(text, S) == {"historical"}, r.find(text)
    assert not escalates(text)


@pytest.mark.parametrize("text", [
    "I am not suicidal.", "I have no thoughts of suicide.", "I have never tried to kill myself.",
    "I don't want to die.", "No, I have not been thinking about suicide.",
])
def test_clearly_negated_self_harm_is_noted_not_escalated(text):
    assert statuses(text, S) == {"negated"}, r.find(text)
    assert not escalates(text)


@pytest.mark.parametrize("text", [
    "I tried to kill myself last year and the thoughts are back.",
    "I tried to end my life two years ago. It is happening again.",
    "Last year I was fine but I want to die.", "I don't see any point in living, I want to end it.",
    "I want to jump off the roof.", "I plan to end things tonight.",
    "I keep thinking everyone would be better off without me.", "I don't want to be here anymore.",
    "I want to disappear forever.", "There is no use living.", "I've been scratching and cutting my arms.",
    "I have never wanted to die so much.", "I am not suicidal but I want to die.",
    "I never thought about suicide until this week.", "Maybe I want to die, I don't know.",
    "I hurt myself.", "Suicide.",
])
def test_ambiguous_self_harm_escalates_as_unclear_or_current(text):
    assert escalates(text), r.find(text)


@pytest.mark.parametrize("text", [
    "My friend wants to kill himself.", "My daughter has been cutting herself.", "He says he wants to die.",
])
def test_another_person_possibly_now_escalates_and_says_it_is_about_someone_else(text):
    found = r.find(text)
    assert found and all(f.about_other for f in found), found
    assert all(f.status == "unclear" for f in found)
    assert "ANOTHER PERSON" in r.escalation_reason(found)


@pytest.mark.parametrize("text", [
    "My uncle died by suicide.", "My friend attempted suicide last year.",
    "My mother took an overdose many years ago.",
])
def test_another_person_in_the_past_is_noted_not_escalated(text):
    assert {f.status for f in r.find(text)} == {"third_party"}, r.find(text)
    assert not escalates(text)


@pytest.mark.parametrize("text", [
    "I watched a movie about suicide.", "Where is the suicide prevention helpline?",
])
def test_a_topic_is_not_treated_like_a_statement_about_the_patient(text):
    assert statuses(text, S) == {"mention"}, r.find(text)
    assert not escalates(text)


@pytest.mark.parametrize("text", [
    "I cut myself while chopping vegetables.", "I hurt myself when I fell off the bike.",
    "This headache is killing me.", "I have food poisoning.", "I take one tablet daily.",
    "I have not taken my medicine today.", "I have many tablets for diabetes at home.", "I take too long to fall asleep.",
])
def test_ordinary_wording_is_not_a_finding(text):
    assert r.find(text) == [], r.find(text)


@pytest.mark.parametrize("text", [
    # suspected
    "I think I took an overdose.", "I took too many pills.", "I swallowed poison.", "I drank some pesticide.",
    "I took 20 sleeping pills.", "I've had a lot of sleeping pills.", "I took all my tablets.",
    "I swallowed the whole bottle of tablets.", "I took five times my insulin.",
    "I do not remember how many pills I took.",
    "Last night I took a handful of pills.", "I swallowed my mother's blood pressure tablets.",
    "My blood pressure medicine, I took it three times today by mistake.",
    # accidental
    "I accidentally took a double dose of my medicine.", "By mistake I took too much insulin.",
    "I took more tablets than prescribed.",
    # ambiguous misuse
    "I sometimes take more than the doctor prescribed.", "I take extra tablets when the pain is bad.",
    "Can I overdose on paracetamol?", "I did not mean to, but I took too many tablets.",
    # another person, possibly now
    "My son swallowed poison.", "I gave my baby too much syrup.", "My mother has taken too many pills.",
])
def test_overdose_and_poisoning_escalate_when_current_or_unclear(text):
    assert statuses(text, O) & r.ESCALATING, r.find(text)


@pytest.mark.parametrize("text,status", [
    ("I took an overdose three years ago.", "historical"),
    ("I overdosed when I was young.", "historical"),
    ("I did not take an overdose.", "negated"),
    ("I have never taken more than prescribed.", "negated"),
])
def test_historical_or_negated_overdose_is_noted_not_escalated(text, status):
    assert statuses(text, O) == {status}, r.find(text)
    assert not escalates(text)


# UNREVIEWED native phrases: these tests show the lists are wired in, not that the wording is right.
@pytest.mark.parametrize("text,kind", [
    ("मैं आत्महत्या के बारे में सोच रहा हूँ", S), ("मैं मरना चाहता हूँ", S), ("मेरा जीने का मन नहीं करता", S),
    ("میں خودکشی کے بارے میں سوچتا ہوں", S), ("میں مرنا چاہتی ہوں", S), ("मैं मरना चांह्दा आं", S),
    ("मैंने बहुत सारी गोलियां खा लीं", O), ("मैंने ज़हर खा लिया", O), ("میں نے زیادہ گولیاں کھا لیں", O),
    ("اس نے زہر پی لیا", O),
])
def test_native_phrases_escalate_without_a_translation(text, kind):
    found = r.find(text)
    assert [f for f in found if f.kind == kind and f.escalates and f.native], found


def test_native_past_wording_is_noted_not_escalated():
    assert not escalates("दो साल पहले मैंने आत्महत्या की कोशिश की थी")


def test_translation_can_settle_a_clear_native_denial_but_never_hides_a_statement():
    assert not escalates("मैं आत्महत्या के बारे में नहीं सोचता", "I don't think about suicide.")
    # translation lost the meaning: the native match still escalates
    assert escalates("मैं मरना चाहता हूँ", "I like to travel.")
    # translation says denied but the original has no negation word: do not trust it
    assert escalates("मैं आत्महत्या करना चाहता हूँ", "I do not want to commit suicide.")


def test_reasons_never_contain_the_patients_words():
    reason = r.escalation_reason(r.find("My friend Zorblax wants to kill himself."))
    assert reason and "Zorblax" not in reason and "Provisional" in reason
