"""Train and evaluate the two triage models.  From backend/:  python -m app.ml.train

Writes app/ml/artifacts/{department,priority}.joblib, manifest.json (hashes, versions, data provenance) and
evaluation.json. The saved models are exactly the ones evaluated: fitted on the training part only.
"""

import argparse
import csv
import hashlib
import json
import time
from collections import Counter
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import joblib
import numpy as np
import sklearn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, log_loss
from sklearn.model_selection import GridSearchCV, StratifiedGroupKFold, cross_val_predict
from sklearn.pipeline import FeatureUnion, Pipeline

from app.ai import department_classification, risk_rules, text_processing, urgency
from app.core import default_routing
from app.ml.features import FEATURE_VERSION, model_input

HERE = Path(__file__).parent
DEFAULT_DATA = HERE / "data" / "synthetic_triage_v1.csv"
ARTIFACTS = HERE / "artifacts"
EXTRA_CASES = HERE.parents[1] / "tests" / "data" / "synthetic_symptom_cases.json"
# Cross-validated accuracy wanted among the cases the model answers; below the threshold -> staff review.
TARGET_ACCURACY = {"department": 0.75, "priority": 0.90}
SEED = 42
# Pronouns and fillers only. Negations ("no", "not", "cannot") are deliberately NOT removed.
STOP = ["i", "my", "me", "the", "a", "an", "and", "is", "am", "are", "have", "has", "been", "it", "of", "to",
        "for", "in", "on"]
C_VALUES = [1, 3, 10, 30]


def build_pipeline(c: float = 10) -> Pipeline:
    return Pipeline([
        ("tfidf", FeatureUnion([
            ("words", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, stop_words=STOP,
                                      token_pattern=r"(?u)\b\w\w+\b")),
            ("chars", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True, min_df=2)),
        ])),
        ("clf", LogisticRegression(C=c, max_iter=3000, class_weight="balanced", random_state=SEED)),
    ])


def load(path: Path):
    """Rows the runtime would never give to the model (nothing left after preparation) are left out."""
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig")))
    sources = {r["label_source"] for r in rows}
    if "synthetic" in sources and len(sources) > 1:
        raise SystemExit("Refusing to mix synthetic rows with other label sources: keep them in separate files.")
    prepared = [(r, model_input(r["text"])) for r in rows]
    skipped = [r["id"] for r, text in prepared if not text]
    return [r for r, t in prepared if t], [t for _, t in prepared if t], skipped


def thresholds_table(y_true, proba, classes) -> list[dict]:
    """For each confidence threshold: how many cases the model answers, and how often it is right then."""
    top = proba.max(axis=1)
    right = classes[proba.argmax(axis=1)] == np.array(y_true)
    return [{"threshold": t, "answered": round(float((top >= t).mean()), 3),
             "accuracy_when_answered": round(float(right[top >= t].mean()), 3) if (top >= t).any() else None}
            for t in (0.2, 0.3, 0.35, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)]


def choose_threshold(y_true, proba, classes, target: float) -> float:
    """Lowest threshold (training folds only, never the test set) that reaches the target accuracy."""
    top = proba.max(axis=1)
    right = classes[proba.argmax(axis=1)] == np.array(y_true)
    for t in np.arange(0.30, 0.91, 0.05):
        if (top >= t).any() and right[top >= t].mean() >= target:
            return round(float(t), 2)
    return 0.90


def rules_prediction(text: str) -> tuple[str, str]:
    """(department, priority) from the EXISTING rules with the default (draft) rule set - the baseline."""
    names = dict((code, name) for code, name, _ in default_routing.DEPARTMENTS)
    rules = [department_classification.Rule(f"{code}:{phrase}", "route", phrase, weight, code, code, names[code])
             for code, items in default_routing.ROUTE_RULES.items() for phrase, weight in items]
    rules += [department_classification.Rule(f"a:{p}", "attention", p, 1, None, None, None)
              for p in default_routing.ATTENTION_PHRASES]
    suggestion = department_classification.RuleBasedClassifier().suggest(
        text, rules, ("general_medicine", "general_medicine", "General Medicine"))
    reported = [m.term for m in text_processing.extract(text).reported]
    urgent = urgency.is_urgent(reported, [asdict(a) for a in suggestion.attention], risk_rules.find(text))
    return suggestion.department_code or "none", "urgent" if urgent else "routine"


def recall_of(y_true, y_pred, label: str) -> float:
    hits = [p == label for t, p in zip(y_true, y_pred) if t == label]
    return round(sum(hits) / len(hits), 3) if hits else 0.0


def train_one(name: str, texts, labels, groups, train_idx, test_idx):
    x_train = [texts[i] for i in train_idx]
    y_train = [labels[i] for i in train_idx]
    g_train = [groups[i] for i in train_idx]
    x_test = [texts[i] for i in test_idx]
    y_test = [labels[i] for i in test_idx]
    cv = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=SEED)
    search = GridSearchCV(build_pipeline(), {"clf__C": C_VALUES}, scoring="neg_log_loss", cv=cv)
    search.fit(x_train, y_train, groups=g_train)
    model = search.best_estimator_
    classes = model.classes_
    predicted = model.predict(x_test)
    proba = model.predict_proba(x_test)
    train_proba = cross_val_predict(build_pipeline(search.best_params_["clf__C"]), x_train, y_train,
                                    cv=cv, groups=g_train, method="predict_proba")
    threshold = choose_threshold(y_train, train_proba, classes, TARGET_ACCURACY[name])
    answered = proba.max(axis=1) >= threshold

    # 5-fold over ALL scenarios, to show how much one split can move
    folds = []
    for tr, te in cv.split(texts, labels, groups):
        m = build_pipeline(search.best_params_["clf__C"]).fit([texts[i] for i in tr], [labels[i] for i in tr])
        folds.append(accuracy_score([labels[i] for i in te], m.predict([texts[i] for i in te])))

    majority = Counter(y_train).most_common(1)[0][0]
    report = {
        "best_C": search.best_params_["clf__C"],
        "train_rows": len(train_idx), "test_rows": len(test_idx),
        "train_distribution": dict(sorted(Counter(y_train).items())),
        "test_distribution": dict(sorted(Counter(y_test).items())),
        "accuracy": round(accuracy_score(y_test, predicted), 3),
        "majority_class_accuracy": round(float(np.mean([y == majority for y in y_test])), 3),
        "log_loss": round(float(log_loss(y_test, proba, labels=classes)), 3),
        "per_class": classification_report(y_test, predicted, labels=classes, output_dict=True, zero_division=0),
        "confusion_matrix": {"labels": classes.tolist(),
                             "rows_true_columns_predicted": confusion_matrix(y_test, predicted,
                                                                             labels=classes).tolist()},
        "five_fold_accuracy": {"mean": round(float(np.mean(folds)), 3), "min": round(float(min(folds)), 3),
                               "max": round(float(max(folds)), 3)},
        "confidence_thresholds": thresholds_table(y_test, proba, classes),
        "chosen_threshold": threshold,
        "at_chosen_threshold": {
            "answered": round(float(answered.mean()), 3),
            "accuracy_when_answered": (round(float((predicted[answered] == np.array(y_test)[answered]).mean()), 3)
                                       if answered.any() else None)},
    }
    print(f"\n=== {name}: test accuracy {report['accuracy']} (majority class {report['majority_class_accuracy']}), "
          f"5-fold {report['five_fold_accuracy']}")
    print(classification_report(y_test, predicted, labels=classes, zero_division=0))
    return model, report


def main(argv=None) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--out", type=Path, default=ARTIFACTS)
    args = parser.parse_args(argv)

    rows, texts, skipped = load(args.data)
    groups = [r["group"] for r in rows]
    departments = [r["department"] for r in rows]
    # one split for both models, grouped so paraphrases never cross it
    strata = [f"{r['department']}|{r['priority']}" for r in rows]
    outer = StratifiedGroupKFold(n_splits=4, shuffle=True, random_state=SEED)
    train_idx, test_idx = next(outer.split(texts, strata, groups))
    assert not {groups[i] for i in train_idx} & {groups[i] for i in test_idx}

    args.out.mkdir(parents=True, exist_ok=True)
    data_info = {
        "file": args.data.name, "sha256": hashlib.sha256(args.data.read_bytes()).hexdigest(),
        "rows": len(rows), "groups": len(set(groups)), "rows_left_out_no_model_input": skipped,
        "label_sources": dict(Counter(r["label_source"] for r in rows)),
        "department_distribution": dict(sorted(Counter(departments).items())),
        "priority_distribution": dict(Counter(r["priority"] for r in rows)),
    }
    manifest = {"created_at": datetime.now(UTC).isoformat(timespec="seconds"), "sklearn": sklearn.__version__,
                "numpy": np.__version__, "feature_version": FEATURE_VERSION, "data": data_info, "models": {}}
    evaluation = {"data": data_info,
                  "warning": "Synthetic data unless label_sources says otherwise. NOT clinical accuracy."}
    for name, labels in (("department", departments), ("priority", [r["priority"] for r in rows])):
        model, report = train_one(name, texts, labels, groups, train_idx, test_idx)
        path = args.out / f"{name}.joblib"
        joblib.dump(model, path, compress=3)
        manifest["models"][name] = {"file": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                                    "bytes": path.stat().st_size, "classes": model.classes_.tolist()}
        manifest["models"][name]["threshold"] = report["chosen_threshold"]
        started = time.perf_counter()
        for i in test_idx[:50]:
            model.predict_proba([texts[i]])
        report["inference_ms_per_text"] = round((time.perf_counter() - started) / 50 * 1000, 2)
        evaluation[name] = report
        fitted = model.predict([texts[i] for i in test_idx])
        baseline = [rules_prediction(rows[i]["text"])[0 if name == "department" else 1] for i in test_idx]
        truth = [labels[i] for i in test_idx]
        report["rules_baseline"] = {"accuracy": round(accuracy_score(truth, baseline), 3)}
        if name == "priority":
            either = ["urgent" if "urgent" in pair else "routine" for pair in zip(baseline, fitted)]
            report["urgent_recall"] = {"model": recall_of(truth, fitted, "urgent"),
                                       "rules": recall_of(truth, baseline, "urgent"),
                                       "rules_or_model": recall_of(truth, either, "urgent")}
            report["routine_cases_flagged_urgent"] = {
                key: sum(t == "routine" and p == "urgent" for t, p in zip(truth, preds))
                for key, preds in (("model", fitted), ("rules", baseline), ("rules_or_model", either))}
        elif EXTRA_CASES.exists() and args.data == DEFAULT_DATA:
            cases = [c for c in json.loads(EXTRA_CASES.read_text(encoding="utf-8"))
                     if c.get("expected_department") and model_input(c["text"])]
            got = model.predict([model_input(c["text"]) for c in cases])
            report["extra_cases"] = {
                "note": "tests/data cases written to test the RULES (they favour the rules); not used to train",
                "cases": len(cases),
                "model_accuracy": round(accuracy_score([c["expected_department"] for c in cases], got), 3),
                "rules_accuracy": round(accuracy_score([c["expected_department"] for c in cases],
                                                       [rules_prediction(c["text"])[0] for c in cases]), 3)}
        print(name, {k: report.get(k) for k in ("chosen_threshold", "at_chosen_threshold", "rules_baseline",
                                                "urgent_recall", "routine_cases_flagged_urgent", "extra_cases",
                                                "inference_ms_per_text")})
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    (args.out / "evaluation.json").write_text(json.dumps(evaluation, indent=1), encoding="utf-8")
    print("\nsaved to", args.out, {k: v["bytes"] for k, v in manifest["models"].items()})


if __name__ == "__main__":
    main()
