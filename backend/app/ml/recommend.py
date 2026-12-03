"""How model output may be used. Rules first; the models advise.

Department: the model only fills a gap (rules matched nothing, recognised no health concern, or tied) and
only when confident. It never replaces a department the rules matched; a confident disagreement is shown to
staff.

Priority: SHADOW ONLY. Stored beside the analysis for later evaluation; nothing reads it to decide anything and
it never writes the saved priority. An emergency rule overrides it; low confidence, unfamiliar or non-English text, uncertain evidence or a model failure mean
"staff_review".
"""

from app.ai.department_classification import NO_CONCERN, Suggestion
from app.ml import model

ML_CONFIDENCE_NOTE = ("Probability from an experimental model trained on synthetic data. It is not a measure of "
                      "clinical correctness. Staff must confirm.")
USED_REASON = ("Suggested by the experimental text model (synthetic training data) because the routing rules "
               "did not decide. Check it.")


def department(suggestion: Suggestion, english_text: str, departments: dict[str, tuple[str, str]]) -> dict:
    """departments: code -> (id, name) of ACTIVE departments. May update `suggestion` (see module docstring)."""
    return {**_department(suggestion, english_text, departments), "experimental": True,
            "role": "suggestion for staff to confirm"}


def _department(suggestion: Suggestion, english_text: str, departments: dict[str, tuple[str, str]]) -> dict:
    result = model.predict("department", english_text)
    if result["status"] != "ok":
        return {"status": result["status"], "detail": result.get("detail"), "used": False}
    top = [{"code": code, "name": departments[code][1], "probability": p}
           for code, p in result["classes"] if code in departments][:3]
    best_code, best_p = result["classes"][0]
    out = {"status": "ok", "used": False, "top": top, "threshold": result["threshold"],
           "familiar_words": result["familiar_words"], "model": result["model"],
           "code": best_code, "probability": best_p,
           "name": departments.get(best_code, (None, best_code))[1]}
    if best_code not in departments:
        out["agreement"] = "inactive_department"
    elif not result["confident"]:
        out["agreement"] = "low_confidence"
    elif suggestion.status == "matched":
        out["agreement"] = "agrees" if best_code == suggestion.department_code else "conflict"
        if out["agreement"] == "conflict":
            suggestion.review_reasons.append(
                f"The routing rules and the experimental text model disagree: {suggestion.department_name} "
                f"or {out['name']}?")
    elif suggestion.status == "default" and best_code == suggestion.department_code:
        out["agreement"] = "agrees"
    elif suggestion.status == "ambiguous" and best_code not in {c.code for c in suggestion.candidates}:
        out["agreement"] = "conflict"
        suggestion.review_reasons.append(
            f"The experimental text model suggests {out['name']}, which none of the tied rules point to.")
    elif suggestion.status in ("default", "ambiguous", "no_rules", "out_of_scope"):
        out["agreement"], out["used"] = "fills_gap", True
        if suggestion.status == "out_of_scope":
            suggestion.review_reasons = [r for r in suggestion.review_reasons if r != NO_CONCERN]
            suggestion.review_reasons.append(
                "The routing rules recognised no health concern in these words: read them.")
        suggestion.status = "ml"
        suggestion.department_id, suggestion.department_name = departments[best_code]
        suggestion.department_code = best_code
        suggestion.classifier = "rules+ml"
        suggestion.confidence, suggestion.confidence_note = best_p, ML_CONFIDENCE_NOTE
        suggestion.review_reasons.append(USED_REASON)
    return out


def priority(english_text: str, *, emergency: bool, doubts: list[str]) -> dict:
    """`emergency`: any deterministic urgency rule matched. `doubts`: reasons the evidence is not clear-cut."""
    result = model.predict("priority", english_text)
    out = {"status": result["status"], "emergency_rule": emergency, "model_class": None, "probability": None,
           "reasons": [], "experimental": True, "shadow_only": True}
    if result["status"] == "ok":
        label, p = result["classes"][0]
        out.update(model_class=label, probability=p, threshold=result["threshold"], model=result["model"],
                   familiar_words=result["familiar_words"])
    if emergency:
        out["recommendation"], out["source"] = "urgent", "emergency_rule"
        if out["model_class"] == "routine":
            out["reasons"].append("The model said routine; the emergency rule overrides it.")
        return out
    out["source"] = "model"
    if result["status"] != "ok":
        out["recommendation"] = "staff_review"
        out["reasons"].append(result.get("detail") or "The model gave no answer.")
    elif not result["confident"]:
        out["recommendation"] = "staff_review"
        out["reasons"].append("The model is not confident enough (low probability or unfamiliar words).")
    elif out["model_class"] == "routine" and doubts:
        out["recommendation"] = "staff_review"
        out["reasons"] += doubts
    else:
        out["recommendation"] = out["model_class"]
    return out
