"""The experimental triage models: training, safe loading, how their advice may be used, and the API flow.

They are trained here from the SYNTHETIC dataset into a temporary folder. Nothing in this file measures
clinical accuracy; it checks that the pipeline behaves safely.
"""

import csv
import json
import shutil
import socket

import pytest

from app.ai import department_classification
from app.ai.model_loader import translation_slot
from app.ai.translation import TranslationResult
from app.core import default_routing
from app.core.config import get_settings
from app.core.consent import CONSENT_VERSION
from app.core.enums import Role
from app.ml import model, recommend, train
from app.ml.features import model_input

CODES = {code for code, _, _ in default_routing.DEPARTMENTS}
DEPARTMENTS = {code: (f"id-{code}", name) for code, name, _ in default_routing.DEPARTMENTS}
ROWS = list(csv.DictReader(train.DEFAULT_DATA.open(encoding="utf-8")))
CONSENT = {"version": CONSENT_VERSION, "granted": True, "language": "en"}


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    out = tmp_path_factory.mktemp("ml-models")
    train.main(["--out", str(out)])
    return out


@pytest.fixture
def models(trained, monkeypatch):
    monkeypatch.setattr(get_settings(), "ml_artifacts_dir", str(trained))
    model.reset()
    yield trained
    model.reset()


def fake(label: str, probability: float = 0.99, confident: bool = True, others=("general_medicine",)):
    def predict(name, text):
        return {"status": "ok", "classes": [(label, probability), *((o, 0.001) for o in others if o != label)],
                "threshold": 0.7, "familiar_words": 1.0, "confident": confident, "model": {"synthetic": True}}
    return predict


def rule_result(status="default", code="general_medicine", candidates=()):
    return department_classification.Suggestion(
        status, f"id-{code}" if code else None, code, code, list(candidates), [], "v")


# ---------------------------------------------------------------- data and training

def test_dataset_is_marked_synthetic_and_uses_only_existing_departments():
    assert {r["label_source"] for r in ROWS} == {"synthetic"} and {r["reviewed_by"] for r in ROWS} == {""}
    assert {r["department"] for r in ROWS} == CODES
    assert {r["priority"] for r in ROWS} == {"routine", "urgent"}
    assert len({r["text"].lower() for r in ROWS}) == len(ROWS)


def test_training_writes_models_manifest_and_an_honest_report(trained):
    manifest = json.loads((trained / "manifest.json").read_text())
    report = json.loads((trained / "evaluation.json").read_text())
    assert set(manifest["models"]) == {"department", "priority"}
    skipped = manifest["data"]["rows_left_out_no_model_input"]
    assert manifest["data"]["label_sources"] == {"synthetic": len(ROWS) - len(skipped)}
    assert "NOT clinical accuracy" in report["warning"]
    for name in ("department", "priority"):
        assert report[name]["confusion_matrix"]["labels"] == manifest["models"][name]["classes"]
        assert {"per_class", "accuracy", "chosen_threshold", "rules_baseline"} <= set(report[name])


def test_synthetic_and_real_labels_cannot_be_mixed(tmp_path):
    mixed = tmp_path / "mixed.csv"
    header = "id,group,text,department,priority,label_source,reviewed_by\n"
    mixed.write_text(header + "a,a,I have a rash.,dermatology,routine,synthetic,\n"
                     "b,b,I have a cough.,pulmonology,routine,clinician,AB\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="Refusing to mix"):
        train.main(["--data", str(mixed), "--out", str(tmp_path / "out")])
    assert not (tmp_path / "out").exists()


# ---------------------------------------------------------------- predictions

@pytest.mark.parametrize("code", sorted(CODES))
def test_every_department_is_a_class_and_is_learned(models, code):
    """A pipeline check on the training data itself, NOT an accuracy figure."""
    texts = [r["text"] for r in ROWS if r["department"] == code and model_input(r["text"])]
    results = [model.predict("department", t) for t in texts]
    right = sum(r["status"] == "ok" and r["classes"][0][0] == code for r in results)
    assert right >= 0.7 * len(texts)
    first = results[0]
    assert {c for c, _ in first["classes"]} == CODES
    assert sum(p for _, p in first["classes"]) == pytest.approx(1, abs=0.02)


@pytest.mark.parametrize("label", ["routine", "urgent"])
def test_both_priority_classes_are_predicted(models, label):
    texts = [r["text"] for r in ROWS if r["priority"] == label and model_input(r["text"])]
    assert sum(model.predict("priority", t)["classes"][0][0] == label for t in texts) >= 0.7 * len(texts)


@pytest.mark.parametrize("text", ["zorble quandary flimflam vexillology", "mujhe do din se bukhar hai",
                                  "The spreadsheet macro corrupts my quarterly invoice template"])
def test_unseen_or_unfamiliar_words_are_never_confident(models, text):
    result = model.predict("department", text)
    assert result["status"] != "ok" or not result["confident"]
    assert recommend.priority(text, emergency=False, doubts=[])["recommendation"] == "staff_review"


def test_untranslated_script_is_not_given_to_the_model(models):
    assert model.predict("department", "मुझे दो दिन से बुखार है")["status"] == "unsupported_language"
    assert model.predict("priority", "مجھے بخار ہے")["status"] == "unsupported_language"


@pytest.mark.parametrize("text", ["I do not have chest pain.", "I had a cough last year.",
                                  "My mother has a headache.", "No fever, no cough."])
def test_denied_past_and_other_persons_symptoms_are_not_model_input(models, text):
    assert model_input(text) == ""
    assert model.predict("department", text)["status"] == "no_input"
    assert recommend.priority(text, emergency=False, doubts=[])["recommendation"] == "staff_review"


def test_the_current_part_of_a_mixed_description_is_kept():
    prepared = model_input("I had chest pain last year, but now I have a rash. My father has a cough.")
    assert "rash" in prepared and "chest" not in prepared and "cough" not in prepared


# ---------------------------------------------------------------- how department advice may be used

def test_confident_model_fills_a_gap_the_rules_left(monkeypatch):
    monkeypatch.setattr(model, "predict", fake("dermatology"))
    s = rule_result()
    out = recommend.department(s, "text", DEPARTMENTS)
    assert out["agreement"] == "fills_gap" and out["used"]
    assert (s.status, s.department_code, s.classifier, s.confidence) == ("ml", "dermatology", "rules+ml", 0.99)


def test_model_never_replaces_a_matched_rule_department(monkeypatch):
    monkeypatch.setattr(model, "predict", fake("dermatology"))
    s = rule_result("matched", "cardiology")
    out = recommend.department(s, "text", DEPARTMENTS)
    assert out["agreement"] == "conflict" and not out["used"]
    assert s.status == "matched" and s.department_code == "cardiology"
    assert any("disagree" in r for r in s.review_reasons)


def test_low_confidence_inactive_department_and_tie_outsider_are_not_used(monkeypatch):
    monkeypatch.setattr(model, "predict", fake("dermatology", 0.2, confident=False))
    s = rule_result()
    assert recommend.department(s, "text", DEPARTMENTS)["agreement"] == "low_confidence" and s.status == "default"

    monkeypatch.setattr(model, "predict", fake("dermatology"))
    active = {k: v for k, v in DEPARTMENTS.items() if k != "dermatology"}
    s = rule_result()
    assert recommend.department(s, "text", active)["agreement"] == "inactive_department" and s.status == "default"

    tied = [department_classification.Candidate("id-x", code, code, 5) for code in ("ent", "dental")]
    s = rule_result("ambiguous", None, tied)
    assert recommend.department(s, "text", DEPARTMENTS)["agreement"] == "conflict" and s.department_code is None


def test_model_is_asked_when_the_rules_recognise_nothing(monkeypatch):
    monkeypatch.setattr(model, "predict", fake("ophthalmology", 0.2, confident=False))
    s = rule_result("out_of_scope", None)
    s.review_reasons.append(department_classification.NO_CONCERN)
    assert recommend.department(s, "t", DEPARTMENTS)["used"] is False
    assert s.status == "out_of_scope" and s.department_code is None

    monkeypatch.setattr(model, "predict", fake("ophthalmology"))
    assert recommend.department(s, "t", DEPARTMENTS)["used"] is True
    assert s.status == "ml" and s.department_code == "ophthalmology"
    assert department_classification.NO_CONCERN not in s.review_reasons
    assert any("recognised no health concern" in r for r in s.review_reasons)


@pytest.mark.parametrize("text", ["The cricket match was great and the weather is nice.",
                                  "Please help me book a train ticket for tomorrow.",
                                  "Can you tell me the parking charges at the hospital?"])
def test_off_topic_words_do_not_get_a_department(models, text):
    result = model.predict("department", text)
    assert result["status"] != "ok" or not result["confident"]


# ---------------------------------------------------------------- how priority advice may be used

def test_emergency_rule_overrides_a_confident_routine_prediction(monkeypatch):
    monkeypatch.setattr(model, "predict", fake("routine", others=("urgent",)))
    out = recommend.priority("text", emergency=True, doubts=[])
    assert (out["recommendation"], out["source"], out["model_class"]) == ("urgent", "emergency_rule", "routine")


def test_conflicting_evidence_blocks_routine_but_not_urgent(monkeypatch):
    monkeypatch.setattr(model, "predict", fake("routine", others=("urgent",)))
    assert recommend.priority("t", emergency=False, doubts=["unsure"])["recommendation"] == "staff_review"
    assert recommend.priority("t", emergency=False, doubts=[])["recommendation"] == "routine"
    monkeypatch.setattr(model, "predict", fake("urgent", others=("routine",)))
    assert recommend.priority("t", emergency=False, doubts=["unsure"])["recommendation"] == "urgent"


# ---------------------------------------------------------------- unavailable, damaged, offline

def test_missing_models_report_why(monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "ml_artifacts_dir", str(tmp_path))
    model.reset()
    assert model.predict("department", "I have a rash")["status"] == "unavailable"
    assert recommend.priority("I have a rash", emergency=False, doubts=[])["recommendation"] == "staff_review"
    assert recommend.priority("x", emergency=True, doubts=[])["recommendation"] == "urgent"


@pytest.mark.parametrize("damage", ["model_bytes", "manifest", "version", "features", "unpicklable"])
def test_damaged_or_mismatched_files_are_refused(trained, monkeypatch, tmp_path, damage):
    folder = tmp_path / "copy"
    shutil.copytree(trained, folder)
    manifest = json.loads((folder / "manifest.json").read_text())
    if damage == "model_bytes":
        (folder / "department.joblib").write_bytes((folder / "department.joblib").read_bytes()[:-50])
    elif damage == "manifest":
        (folder / "manifest.json").write_text("{not json")
    elif damage == "version":
        manifest["sklearn"] = "0.0.1"
    elif damage == "features":
        manifest["feature_version"] = "features-0"
    else:  # right checksum, unreadable content
        import hashlib

        (folder / "department.joblib").write_bytes(b"not a model")
        manifest["models"]["department"]["sha256"] = hashlib.sha256(b"not a model").hexdigest()
    if damage != "manifest":
        (folder / "manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(get_settings(), "ml_artifacts_dir", str(folder))
    model.reset()
    assert model.predict("department", "I have a rash")["status"] == "unavailable"


def test_disabled_by_setting(models, monkeypatch):
    monkeypatch.setattr(get_settings(), "ml_enabled", False)
    assert model.predict("department", "I have a rash")["status"] == "disabled"


def test_loading_and_inference_need_no_network(models, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("network used")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    for name in model.NAMES:
        assert model.predict(name, "I have an itchy red rash on my arms")["status"] == "ok"


# ---------------------------------------------------------------- the real application flow

class FixedTranslator:
    def __init__(self, english):
        self.english = english

    def translate(self, text, language):
        return TranslationResult(self.english, "test-translator", "0" * 10, "cpu", 1)


@pytest.fixture
def submit(client, departments):
    count = {"n": 0}

    def run(content: str, lang: str = "en", english: str | None = None) -> str:
        if english:
            translation_slot.override(FixedTranslator(english))
        count["n"] += 1
        r = client.post("/api/patients/register", json={
            "full_name": f"Synthetic Model Patient {count['n']}", "phone": f"98555222{count['n']:02d}",
            "date_of_birth": "1991-04-04", "gender": "male", "password": "Model-Synthetic-1", "consent": CONSENT})
        assert r.status_code in (200, 201), r.text
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        cid = client.post("/api/conversations", headers=h).json()["id"]
        r = client.post(f"/api/conversations/{cid}/messages", headers=h, json={"content": content, "language": lang})
        assert r.status_code == 201, r.text
        r = client.post(f"/api/conversations/{cid}/submit", headers=h)
        assert r.status_code == 201, r.text
        return r.json()["id"]

    yield run
    translation_slot.reset()


@pytest.fixture
def staff_view(client, auth_headers):
    headers = auth_headers(Role.STAFF)

    def get(intake_id):
        r = client.get(f"/api/intakes/{intake_id}", headers=headers)
        assert r.status_code == 200, r.text
        return r.json()

    return get


def test_staff_receive_model_advice_with_confidence(models, submit, staff_view):
    view = staff_view(submit("I have an itchy red rash on my arms for a few days."))
    ml = view["analysis"]["suggestion"]["ml"]
    assert ml["department"]["status"] == "ok" and ml["department"]["top"][0]["probability"] > 0
    assert ml["priority"]["status"] == "ok" and ml["priority"]["model_class"] in ("routine", "urgent")
    assert ml["priority"]["model"]["synthetic"] is True
    assert view["priority"] == "normal"


def test_a_model_chosen_department_reaches_staff_and_is_labelled(models, submit, staff_view, monkeypatch):
    monkeypatch.setattr(model, "predict", fake("dental"))
    view = staff_view(submit("Something odd is bothering me and I feel unwell."))
    sug = view["analysis"]["suggestion"]
    assert sug["status"] == "ml" and sug["department_code"] == "dental" and sug["classifier"] == "rules+ml"
    row = next(r for r in view["field_evidence"] if "text model" in json.dumps(r))
    assert "synthetic" in json.dumps(row)


def test_saved_priority_is_never_changed_by_the_model(models, submit, staff_view, monkeypatch):
    monkeypatch.setattr(model, "predict", fake("urgent", others=("routine",)))
    view = staff_view(submit("I have an itchy rash."))
    assert view["analysis"]["suggestion"]["ml"]["priority"]["recommendation"] == "urgent"
    assert view["priority"] == "normal"

    monkeypatch.setattr(model, "predict", fake("routine", others=("urgent",)))
    view = staff_view(submit("I have chest pain right now."))
    advice = view["analysis"]["suggestion"]["ml"]["priority"]
    assert view["priority"] == "urgent"
    assert (advice["recommendation"], advice["source"]) == ("urgent", "emergency_rule")


def test_self_harm_rule_also_overrides_the_model(models, submit, staff_view, monkeypatch):
    monkeypatch.setattr(model, "predict", fake("routine", others=("urgent",)))
    view = staff_view(submit("I want to kill myself."))
    assert view["priority"] == "urgent"
    assert view["analysis"]["suggestion"]["ml"]["priority"]["recommendation"] == "urgent"


@pytest.mark.parametrize("lang,original,english", [
    ("hi", "मेरी बाँहों पर खुजली वाले लाल दाने हैं", "I have an itchy red rash on my arms."),
    ("ur", "میرے بازوؤں پر خارش والے سرخ دانے ہیں", "I have an itchy red rash on my arms."),
])
def test_hindi_and_urdu_reach_the_model_as_english(models, submit, staff_view, monkeypatch, lang, original,
                                                   english):
    seen = []
    real = model.predict

    def spy(name, text):
        seen.append(text)
        return real(name, text)

    monkeypatch.setattr(model, "predict", spy)
    view = staff_view(submit(original, lang, english))
    assert seen and set(seen) == {english}
    ml = view["analysis"]["suggestion"]["ml"]
    assert ml["department"]["status"] == "ok" and ml["department"]["code"] == "dermatology"
    # machine translation is a doubt: a "routine" answer is not offered as it stands
    assert ml["priority"]["recommendation"] != "routine" or not view["analysis"]["extraction"]["translation_warnings"]


@pytest.mark.parametrize("broken", ["missing", "predict_raises", "advice_raises"])
def test_model_failure_leaves_the_rule_suggestion_working(submit, staff_view, monkeypatch, tmp_path, broken):
    def boom(*args, **kwargs):
        raise RuntimeError("synthetic failure")

    if broken == "predict_raises":
        monkeypatch.setattr(model, "get", boom)
    elif broken == "advice_raises":
        monkeypatch.setattr(recommend, "department", boom)
    view = staff_view(submit("I have knee pain and my knee is swollen."))
    sug = view["analysis"]["suggestion"]
    assert sug["status"] == "matched" and sug["department_code"] == "orthopaedics"
    assert sug["ml"]["priority"]["recommendation"] == "staff_review"
    assert sug["ml"]["department"]["used"] is False


def test_ai_status_shows_the_triage_models(models, client, auth_headers):
    rows = client.get("/api/ai/status", headers=auth_headers(Role.ADMIN)).json()["triage_models"]
    assert {r["name"]: r["state"] for r in rows} == {"department": "ready", "priority": "ready"}
    assert all(r["info"]["synthetic"] for r in rows)
