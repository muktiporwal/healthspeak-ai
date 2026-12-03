"""The ONE definition of "urgent", shared by the chat assistant and the saved intake priority.

These are the existing emergency rules, moved here unchanged so both places always agree:
- a patient-reported (current or uncertain) red-flag symptom, or
- a hospital "attention" routing rule that fired on a current/uncertain mention.

- (PROVISIONAL, pending hospital / clinical review) current or unclear self-harm or overdose /
  poisoning statements, see app.ai.risk_rules.

None of it diagnoses: it only decides whether to show emergency guidance and to flag the intake for
staff first.
"""

from app.ai import risk_rules

# Reported terms that always get emergency guidance instead of more questions.
RED_FLAG_TERMS = frozenset({"chest pain", "breathing difficulty", "fainting"})


def attention_fired(attention: list[dict] | None) -> bool:
    """True if a hospital attention rule matched a current/uncertain (not denied/past) mention."""
    return any(a.get("context") in ("current", "uncertain") for a in (attention or []))


def affected(reported_terms, risk_findings=()) -> tuple[bool, bool]:
    """(the patient may be affected, someone else or an unnamed person may be) - used for the WORDING only."""
    findings = [f for f in risk_findings if f.escalates]
    others = [f for f in findings if f.about_other or f.person == risk_rules.NOT_STATED]
    mine = bool(set(reported_terms) & RED_FLAG_TERMS) or len(findings) > len(others)
    return mine, bool(others)


def is_urgent(reported_terms, attention: list[dict] | None = None, risk_findings=()) -> bool:
    return (bool(set(reported_terms) & RED_FLAG_TERMS) or attention_fired(attention)
            or any(f.escalates for f in risk_findings))
