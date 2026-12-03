"""Run the rule-based extraction + department suggestion for an intake.

Output is stored as an append-only IntakeAnalysis and is always UNCONFIRMED
machine output until a staff member confirms the intake.
"""

import hashlib
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import department_classification, guardrails, text_processing, translation_checks, urgency
from app.core.enums import MessageSender, TranslationStatus
from app.database.models import Department, IntakeAnalysis, IntakeRecord, User
from app.ml import recommend
from app.services import audit_service, department_service, priority_service, safety_service, symptom_service


class NoTextToAnalyse(Exception):
    pass


def analyse(db: Session, intake: IntakeRecord, *, source: str = "english_text",
            actor: User | None = None) -> IntakeAnalysis:
    text = intake.final_text if source == "final_text" else intake.english_text
    if not text:
        raise NoTextToAnalyse
    extraction = text_processing.extract(text)
    summary = text_processing.summarize(extraction)
    extraction_data = extraction.to_dict()
    extraction_data["translation_warnings"] = []
    if source == "english_text" and intake.translation_status == TranslationStatus.COMPLETED.value:
        # The English text is machine output: always say so, and flag lost negations/numbers.
        warnings = translation_checks.check(intake.original_text, text)
        extraction_data["translation_warnings"] = warnings
        extraction_data["review_reasons"] = [translation_checks.MACHINE_TRANSLATION_NOTE, *warnings,
                                             *extraction_data["review_reasons"]]
    extraction_data["review_reasons"] = [
        *guardrails.review_notes(_patient_messages(intake), text),
        *extraction_data["review_reasons"]]
    default = department_service.default_department(db)
    suggestion = department_classification.suggest(
        text, department_service.active_rules(db),
        (str(default.id), default.code, default.name) if default else None,
    )
    safety = safety_service.assess_messages(intake.conversation.messages, english_text=text)
    suggestion_data = _with_model_advice(db, intake, text, extraction, suggestion, safety,
                                         extraction_data["translation_warnings"])
    rec = IntakeAnalysis(
        intake=intake, source=source,
        source_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        extraction=extraction_data, summary=summary, suggestion=suggestion_data,
        suggested_department_id=suggestion.department_id, needs_attention=bool(suggestion.attention),
        engine_version=f"{extraction.engine_version}/{extraction.lexicon_version}",
        ruleset_version=suggestion.ruleset_version,
        created_by_user_id=actor.id if actor else None,
    )
    db.add(rec)
    db.flush()
    priority_service.raise_if_urgent(intake, analysis=rec, safety_reason=safety.risk_reason)  # only raises
    symptom_service.store_from_analysis(db, intake, rec, rec.extraction)
    audit_service.record(db, "intake.analysed", actor_user_id=actor.id if actor else None,
                         target_type="intake", target_id=intake.id,
                         details={"source": source, "status": suggestion.status,
                                  "attention": rec.needs_attention})
    db.commit()
    db.refresh(rec)
    return rec


def _with_model_advice(db: Session, intake: IntakeRecord, text: str, extraction, suggestion, safety,
                       translation_warnings: list[str]) -> dict:
    """The suggestion to store, with the models' advice under "ml". Any failure leaves the rule result."""
    rules_only = suggestion.to_dict()
    try:
        departments = {d.code: (str(d.id), d.name) for d in
                       db.scalars(select(Department).where(Department.is_active.is_(True)))}
        emergency = bool(safety.risk_reason or safety.red_flags
                         or priority_service.chat_was_urgent(intake.conversation)
                         or urgency.is_urgent([m.term for m in extraction.reported], rules_only["attention"]))
        doubts = [*safety.warnings, *translation_warnings]
        if any(m.status == "uncertain" for m in extraction.reported):
            doubts.append("Some symptoms were described with uncertainty.")
        priority = recommend.priority(text, emergency=emergency, doubts=doubts)
        department = recommend.department(suggestion, text, departments)
        return {**suggestion.to_dict(), "ml": {"department": department, "priority": priority}}
    except Exception as exc:  # noqa: BLE001 - the models are optional; the rules are not
        logging.getLogger(__name__).error("Model advice failed (%s)", type(exc).__name__)
        suggestion.status, suggestion.department_id = rules_only["status"], rules_only["department_id"]
        return {**rules_only, "ml": {"department": {"status": "error", "used": False},
                                     "priority": {"status": "error", "recommendation": "staff_review",
                                                  "reasons": ["The model advice failed."]}}}


def _patient_messages(intake: IntakeRecord) -> list[tuple[str, str]]:
    """(original words, language) of the messages that are part of this intake."""
    messages = [(m.content, m.language) for m in intake.conversation.messages
                if m.sender == MessageSender.PATIENT.value and not (m.meta or {}).get("skip_intake")
                ] if intake.conversation else []
    return messages or [(intake.original_text, intake.original_language)]


def analyse_if_possible(db: Session, intake: IntakeRecord, actor: User | None = None) -> None:
    """Called automatically once English text exists. Never blocks the submission."""
    if intake.english_text:
        try:
            analyse(db, intake, source="english_text", actor=actor)
        except Exception:  # noqa: BLE001 - analysis is advisory; never lose the intake
            db.rollback()
            import logging

            logging.getLogger(__name__).exception("Automatic intake analysis failed")
            _escalate_without_analysis(db, intake, actor)


def _escalate_without_analysis(db: Session, intake: IntakeRecord, actor: User | None) -> None:
    """The analysis failed, so keep the existing red-flag rule working and leave a trace for staff."""
    try:
        try:
            rules = department_service.active_rules(db)
        except Exception:  # noqa: BLE001
            db.rollback()
            rules = []
        safety = safety_service.assess_messages(intake.conversation.messages,
                                                english_text=intake.english_text, rules=rules)
        red_flags = safety.red_flags or guardrails.red_flag_terms(intake.english_text)
        urgent = bool(red_flags or safety.risk_reason)
        if urgent:
            priority_service.raise_if_urgent(intake, red_flag=bool(red_flags), safety_reason=safety.risk_reason)
        audit_service.record(db, "intake.analysis_failed", actor_user_id=actor.id if actor else None,
                             target_type="intake", target_id=intake.id, details={"red_flag": urgent})
        db.commit()
    except Exception:  # noqa: BLE001 - the submission itself is already saved
        db.rollback()
        import logging

        logging.getLogger(__name__).exception("Escalation after a failed analysis also failed")


def latest(intake: IntakeRecord) -> IntakeAnalysis | None:
    return intake.analyses[-1] if intake.analyses else None
