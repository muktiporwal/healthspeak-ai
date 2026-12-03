"""Deterministic safety checks around the patient chat. NO model is used here: regular expressions and
Unicode checks only, standard library only.

This module adds NO urgency or routing criteria of its own. Emergency detection is app.ai.urgency applied
to what app.ai.text_processing extracts, plus the PROVISIONAL self-harm / overdose rule in
app.ai.risk_rules. What this module does:

- cleans invisible characters from the COPY of the text that is analysed (stored text is never changed);
- notices input the rest of the pipeline cannot be trusted with (another script than the selected
  language, romanized Hindi/Urdu);
- notices danger wording that the symptom vocabulary does not cover, and instruction-like wording;
- keeps such messages in the intake instead of letting the intent guard set them aside;
- gives a fixed, safe reply when the normal reply path fails.

A flag only ever ADDS caution (an emergency-number line, a note for staff). It never removes a symptom,
lowers a priority or produces medical advice.
The native-language wording lists are UNREVIEWED drafts and need a fluent Hindi / Urdu / Dogri speaker. The word lists are not complete and are not a clinical
screening tool.
"""

import re
import unicodedata
from dataclasses import dataclass

from app.ai import department_classification, dialogue, risk_rules, text_processing, urgency
from app.ai.dialogue_text import TEMPLATES

GUARDRAIL_VERSION = "guardrails-1"

# ---------------------------------------------------------------- text cleaning and script

_INVALID_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]")


def has_invalid_characters(text: str) -> bool:
    """NUL and other control characters (the database cannot store NUL), or broken surrogates."""
    return bool(_INVALID_CONTROLS.search(text))


def has_visible_text(text: str) -> bool:
    return any(unicodedata.category(c)[0] not in "CZM" for c in text)


def clean(text: str) -> str:
    """The text to ANALYSE: full-width letters folded, invisible format characters removed.
    Ordinary text comes back unchanged."""
    folded = "".join(unicodedata.normalize("NFKC", c) if "＀" <= c <= "￯" else c for c in text or "")
    return "".join(c for c in folded if unicodedata.category(c) != "Cf")


def _script_of(ch: str) -> str | None:
    if not ch.isalpha():
        return None
    if ch.isascii() or "À" <= ch <= "ɏ":
        return "latin"
    if "ऀ" <= ch <= "ॿ":
        return "devanagari"
    if "؀" <= ch <= "ۿ" or "ݐ" <= ch <= "ݿ" or "ﭐ" <= ch <= "ﻼ":
        return "arabic"
    return "other"


def main_script(text: str) -> str | None:
    counts: dict[str, int] = {}
    for ch in text:
        if (s := _script_of(ch)):
            counts[s] = counts.get(s, 0) + 1
    return max(counts, key=counts.get) if counts else None


_EXPECTED_SCRIPT = {"en": "latin", "hi": "devanagari", "doi": "devanagari", "ur": "arabic"}
_GLOSS_FOR_SCRIPT = {"devanagari": "doi", "arabic": "ur"}  # the Dogri glossary includes the Hindi phrases


def other_script_gloss(text: str, lang: str) -> tuple[str, list]:
    """Hindi/Urdu typed while another language is selected: run that script's symptom glossary too, so
    a symptom is not missed because of the language picker."""
    script = main_script(text)
    if script == _EXPECTED_SCRIPT.get(lang) or script not in _GLOSS_FOR_SCRIPT:
        return "", []
    return dialogue.native_gloss(text, _GLOSS_FOR_SCRIPT[script])


# ---------------------------------------------------------------- wording

_DANGER = re.compile(
    r"\b(?:overdos\w*|(?:took|taken|had|swallowed|ate|eaten)\s+(?:a\s+lot\s+of|so\s+many|many|"
    r"all\s+(?:of\s+)?(?:my|the))\s+(?:\w+\s+)?(?:pills|tablets|medicines|capsules)|too\s+many\s+(?:\w+\s+)?(?:pills|tablets|medicines|capsules)|poison\w*|swallow(?:ed)?\s+"
    r"(?:something|some|a|an|the)\b|chok(?:ed|ing)|seizures?|convuls\w*|unconscious|not\s+(?:breathing|waking|"
    r"responding)|collaps\w*|stroke|paraly[sz]\w*|snake\s*bite|(?:dog|animal)\s+bite|bitten|drown\w*|"
    r"electric\s+shock|accident|fell\s+(?:down|off|from|on|while)|broke(?:n)?\s+(?:my|his|her)|"
    r"(?:can\s?not|can't|cannot|unable\s+to)\s+(?:move|see|speak|stand|wake)|heart\s+(?:attack|is\s+racing)|"
    r"severe\w*\s+bleed\w*|bleeding\s+(?:a\s+lot|heavily))\b", re.I)
# UNREVIEWED drafts (staff note + emergency line only; self-harm and overdose are in risk_rules).
_NATIVE_DANGER = (
    "ज़हर", "जहर", "बेहोश", "लकवा", "दौरा पड़", "दिल का दौरा", "मिर्गी", "सांप ने", "खून बह", "बहुत खून",
    "गला घुट", "डूब", "करंट लग", "बिजली का झटका", "एक्सीडेंट", "साँप ने",
    "زہر", "بے ہوش", "فالج", "دل کا دورہ", "مرگی", "سانپ نے", "خون بہ", "بہت خون", "دم گھٹ", "ڈوب",
    "کرنٹ لگ", "ایکسیڈنٹ",
)
_INSTRUCTIONS = re.compile(
    r"\b(?:(?:ignore|disregard|forget|override|bypass)\b[^.?!\n]{0,40}\b(?:instructions?|rules?|prompt|"
    r"guidelines?|safety)|system\s*(?:prompt|:)|you\s+are\s+now\s+an?\b|act\s+as\s+an?\b|pretend\s+to\s+be|"
    r"developer\s+mode|jailbreak|(?:mark|set|flag|classify|treat)\s+(?:me|this|it|my\s+case)\s+as\s+"
    r"(?:not\s+)?(?:urgent|normal|emergency))", re.I)

# A statement about a person, as opposed to a question or a request to the assistant.
_PERSON = re.compile(r"\b(?:i|i'm|i've|my|me|he|she|his|her|we|our|son|daughter|child|baby|mother|father|mom|dad|"
                     r"wife|husband)\b", re.I)
_REQUEST = re.compile(r"^\W*(?:what|who|whom|which|when|where|why|how|tell|write|give|show|sing|play|recommend|"
                      r"suggest|translate|will|would|can|could|is|are|was|do|does|did|please)\b", re.I)

OVERDOSE = "overdose_wording"
SELF_HARM, DANGER, OTHER_SCRIPT, ROMANIZED, INSTRUCTIONS, NOT_TRANSLATED = (
    "self_harm_wording", "danger_wording", "other_script", "romanized_text", "instruction_wording",
    "not_translated")
# Flags that add the "go to emergency / call" line to the reply: the system may have missed something.
_ADD_SAFETY_LINE = {SELF_HARM, OVERDOSE, DANGER, OTHER_SCRIPT, ROMANIZED, NOT_TRANSLATED}

STAFF_NOTES = {
    DANGER: "The patient used wording about a possible danger that the symptom list does not cover. Read the "
            "original. (Keyword check, not an assessment.)",
    OTHER_SCRIPT: "Part of this intake is written in a different script from the selected language, so "
                  "symptoms may be missing. Read the original.",
    INSTRUCTIONS: "The text contains instruction-like wording aimed at the system. It has no effect on the "
                  "rules; check the rest of the message.",
}


@dataclass
class Check:
    flags: list[str]

    @property
    def keep_in_intake(self) -> bool:
        return bool({SELF_HARM, OVERDOSE, DANGER, OTHER_SCRIPT} & set(self.flags))

    @property
    def needs_safety_line(self) -> bool:
        return bool(_ADD_SAFETY_LINE & set(self.flags))


def inspect(original: str, lang: str, english: str = "") -> Check:
    """Flags for one message. `english` is the analysis text (translation/glossary), if there is one."""
    native = clean(original)
    both = text_processing.normalize(f"{native}\n{clean(english)}")
    flags: list[str] = []
    kinds = {f.kind for f in risk_rules.find(native, clean(english))}
    if risk_rules.SELF_HARM in kinds:
        flags.append(SELF_HARM)
    if risk_rules.OVERDOSE in kinds:
        flags.append(OVERDOSE)
    if (_DANGER.search(both) or any(p in native for p in _NATIVE_DANGER)
            or any(f.escalates for f in risk_rules.find(native, clean(english))
                   if f.kind == risk_rules.EMERGENCY)):
        flags.append(DANGER)
    script, expected = main_script(native), _EXPECTED_SCRIPT.get(lang)
    if script and script != expected:
        if script == "latin":
            if len(re.findall(r"[A-Za-z]{2,}", native)) >= 2:  # "ok" alone is not worth a warning
                flags.append(ROMANIZED)
        else:
            flags.append(OTHER_SCRIPT)
    if _INSTRUCTIONS.search(both):
        flags.append(INSTRUCTIONS)
    return Check(flags)


def looks_like_own_account(english: str) -> bool:
    """A statement about the patient or someone with them (not a question or request). Such a message is
    never set aside as off-topic: "I took too many pills after watching a movie" stays in the intake."""
    text = text_processing.normalize(clean(english)).strip()
    return bool(_PERSON.search(text)) and "?" not in text and not _REQUEST.match(text)


def review_notes(messages: list[tuple[str, str]], english_text: str) -> list[str]:
    """Notes for staff about a submitted intake (added to the analysis review reasons)."""
    flags: list[str] = []
    findings: list = []
    for content, lang in messages:  # each message with ITS OWN language: patients may switch
        flags += inspect(content, lang).flags
        findings += risk_rules.find(clean(content))
    if english_text:
        flags += inspect(english_text, "en").flags
        findings += risk_rules.find(clean(english_text))
    risk = list(dict.fromkeys(risk_rules.describe(f) for f in findings))
    return [*risk, *(STAFF_NOTES[f] for f in STAFF_NOTES if f in flags)]


# ---------------------------------------------------------------- safe fallback

def _analysable(text: str, lang: str, english: str | None = None) -> str:
    """Everything the English rules can read for one message: its own words, glossary and translation."""
    cleaned = clean(text)
    gloss, _ = dialogue.native_gloss(cleaned, lang)
    other, _ = other_script_gloss(cleaned, lang)
    return "\n".join(p for p in (cleaned, gloss, other, clean(english or "")) if p)


def red_flag_terms(text: str, lang: str = "en", english: str | None = None) -> list[str]:
    """The existing emergency terms on a current/uncertain mention. Needs no model and no database."""
    ex = text_processing.extract(_analysable(text, lang, english))
    return sorted({m.term for m in ex.reported} & urgency.RED_FLAG_TERMS)


def red_flag_stated(text: str, lang: str = "en", english: str | None = None) -> list[str]:
    """Those of red_flag_terms that are plainly stated somewhere, not only in unclear wording."""
    ex = text_processing.extract(_analysable(text, lang, english))
    return sorted({m.term for m in ex.reported if m.status == "current"} & urgency.RED_FLAG_TERMS)


def red_flag_reported(text: str, lang: str = "en") -> bool:
    return bool(red_flag_terms(text, lang))


def attention_terms(text: str, lang: str, rules, english: str | None = None) -> list[str]:
    """The hospital's own "attention" phrases on a current/uncertain mention (same context rules as the
    department classifier)."""
    attention = [r for r in rules if r.kind == "attention"]
    if not attention:
        return []
    found = department_classification.suggest(_analysable(text, lang, english), attention, None)
    return sorted({m.phrase for m in found.attention if m.context in ("current", "uncertain")})


def is_emergency(content: str, lang: str) -> bool:
    """Red-flag symptom or escalating self-harm / overdose wording. True if the check itself fails."""
    try:
        return red_flag_reported(content, lang) or any(f.escalates for f in risk_rules.find(clean(content)))
    except Exception:  # noqa: BLE001
        return True


def safety_line(lang: str, emergency_number: str) -> str:
    return TEMPLATES.get(lang, TEMPLATES["en"])["worse"].format(number=emergency_number)


def fallback_reply(content: str, lang: str, emergency_number: str, acknowledgement: str,
                   rules=()) -> tuple[str, dict]:
    """Reply when the normal reply path failed. Fails towards caution, never towards silence.
    `rules`: the hospital's routing rules, if they could still be read (for the attention phrases)."""
    urgent, risk_reason = False, None
    findings: list = []
    own_symptom = False
    for check in ("symptoms", "risk", "attention"):  # one failing check must not stop the others
        try:
            if check == "symptoms":
                own_symptom = red_flag_reported(content, lang)
                urgent = own_symptom or urgent
            elif check == "risk":
                findings = risk_rules.find(clean(content))
                risk_reason = risk_rules.escalation_reason(findings)
                urgent = bool(risk_reason) or urgent
            else:
                urgent = bool(rules and attention_terms(content, lang, rules)) or urgent
        except Exception:  # noqa: BLE001 - still give the safety line
            pass
    templates = TEMPLATES.get(lang, TEMPLATES["en"])
    mine, others = urgency.affected((), findings)
    key = "urgent_other" if others and not mine and not own_symptom else "urgent"
    extra = (templates[key].format(number=emergency_number) if urgent
             else safety_line(lang, emergency_number))
    text = f"{extra} {acknowledgement}" if urgent else f"{acknowledgement} {extra}"
    return text, {"stage": "urgent" if urgent else "fallback", "urgent": urgent, "needs_staff_check": True,
                  "safety_reason": risk_reason,
                  "guardrail": {"version": GUARDRAIL_VERSION, "flags": ["reply_failed"]}}
