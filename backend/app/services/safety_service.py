"""The safety record of a conversation / intake, as shown to staff.

It is WORKED OUT FROM THE STORED PATIENT MESSAGES every time it is needed, so it does not depend on the
analysis or the translation having succeeded and needs no extra table. Flags recorded at chat time (message
meta) are included. Nothing here is written to logs, and it only ever adds caution.
"""

import logging
from dataclasses import dataclass, field

from app.ai import guardrails, risk_rules
from app.core.enums import ContentLanguage, MessageSender
from app.database.models import IntakeRecord, Message

log = logging.getLogger("healthspeak.safety")

CHECK_FAILED = "The automatic safety check could not run. Read the patient's words."
_CHAT_NOTES = {
    "reply_failed": "The assistant's normal checks failed while the patient was chatting; a fixed safety "
                    "reply was sent.",
    guardrails.NOT_TRANSLATED: "A message could not be translated while the patient was chatting.",
}


@dataclass
class Assessment:
    risk_reason: str | None = None  # self-harm / overdose escalation (provisional rule)
    red_flags: list[str] = field(default_factory=list)  # existing emergency symptoms / attention phrases
    warnings: list[str] = field(default_factory=list)
    statements: list[dict] = field(default_factory=list)  # the patient's own words behind the above
    chat_urgent: bool = False
    unsure: list[str] = field(default_factory=list)  # red flags found only in unclear wording (still urgent)

    @property
    def reasons(self) -> list[str]:
        out = [self.risk_reason] if self.risk_reason else []
        if self.red_flags:
            out.append("Emergency rule matched: " + ", ".join(self.red_flags) + ".")
        if self.unsure:
            out.append("Not clearly stated: the wording about " + ", ".join(self.unsure)
                       + " is uncertain. It is still treated as urgent; check the original words.")
        if self.chat_urgent and not out:
            out.append("Emergency guidance was shown in the chat.")
        return out


def message_findings(m: Message) -> list[risk_rules.Finding]:
    return risk_rules.find(guardrails.clean(m.content), guardrails.clean(m.english_text or ""))


def assess(messages: list[Message], *, english_text: str | None = None, rules=None) -> Assessment:
    """`messages`: all messages of the conversation. `english_text`: the intake's English version, if any.
    `rules`: the hospital's active routing rules, to include its attention phrases."""
    result = Assessment()
    stated: set[str] = set()
    findings: list[risk_rules.Finding] = []
    patient = [m for m in messages if m.sender == MessageSender.PATIENT.value]
    for m in messages:
        meta = m.meta or {}
        if m.sender == MessageSender.ASSISTANT.value and meta.get("urgent"):
            result.chat_urgent = True
        for flag in (meta.get("guardrail") or {}).get("flags", []):
            if flag in _CHAT_NOTES:
                result.warnings.append(_CHAT_NOTES[flag])
    for m in patient:
        own = message_findings(m)
        findings += own
        red = guardrails.red_flag_terms(m.content, m.language, m.english_text)
        stated.update(guardrails.red_flag_stated(m.content, m.language, m.english_text))
        result.unsure += red
        if rules:
            red += guardrails.attention_terms(m.content, m.language, rules, m.english_text)
        result.red_flags += red
        notes = guardrails.review_notes([(m.content, m.language)], m.english_text or "")
        flags = ((m.meta or {}).get("guardrail") or {}).get("flags", [])
        chat_notes = [_CHAT_NOTES[f] for f in flags if f in _CHAT_NOTES]  # e.g. "could not be translated"
        why = list(dict.fromkeys([*notes, *(f"Emergency rule matched: {t}." for t in red), *chat_notes]))
        result.warnings += notes
        if why:
            result.statements.append({"seq": m.seq, "language": m.language, "text": m.content,
                                      "english": m.english_text, "why": why})
    # A translation made after the chat (or typed by staff) may show what the original check could not read.
    if english_text and any(m.language != ContentLanguage.EN.value for m in patient):
        later = risk_rules.find(english_text)
        findings += later
        result.warnings += [risk_rules.describe(f) for f in later]
        later_red = guardrails.red_flag_terms(english_text, "en")
        result.red_flags += later_red
        result.unsure += later_red
        stated.update(guardrails.red_flag_stated(english_text, "en"))
    result.risk_reason = risk_rules.escalation_reason(findings)
    result.red_flags = list(dict.fromkeys(result.red_flags))
    result.unsure = [t for t in dict.fromkeys(result.unsure) if t not in stated]
    result.warnings = list(dict.fromkeys(result.warnings))
    return result


def assess_messages(messages, *, english_text: str | None = None, rules=None) -> Assessment:
    """Never raises: a broken check becomes a visible warning."""
    try:
        return assess(list(messages), english_text=english_text, rules=rules)
    except Exception as exc:  # noqa: BLE001
        log.error("Safety check failed (%s)", type(exc).__name__)  # no message text in the log
        return Assessment(warnings=[CHECK_FAILED])


def assess_intake(intake: IntakeRecord, rules=None) -> Assessment:
    return assess_messages(intake.conversation.messages, english_text=intake.english_text, rules=rules)


def analysis_status(intake: IntakeRecord) -> str:
    if intake.analyses:
        return "completed"
    if intake.english_text:
        return "failed"
    return "waiting_for_translation"
