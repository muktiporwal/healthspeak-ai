"""Transparent, rule-based extraction of what the patient EXPLICITLY said.

Rules of this module (from the project's clinical-safety requirements):
- Only literal (or, conservatively, one-typo) matches are extracted; every item carries the
  exact source words and their position.
- Nothing is inferred: duration, severity, frequency, timing and triggers are only reported
  when stated in the same clause, otherwise they are listed as "not mentioned".
- Every symptom mention gets a context status: current, uncertain, negated, historical or
  third_party ("my mother has a headache"). Only current/uncertain mentions land in
  `reported`; the rest stay visible in their own lists and are never dropped.
- Text that matched nothing is preserved in `unmatched` so staff can see it.
- No diagnosis, no interpretation, no advice. Everything starts as "unreviewed".
"""

import re
import unicodedata
from dataclasses import asdict, dataclass, field

from app.ai.lexicon import (
    ALLERGY_WORDS,
    EXTERNAL_CODES,
    FUZZY_STOPWORDS,
    HEALTH_CUES,
    LEXICON_VERSION,
    MEDICATION_WORDS,
    NEGATION_CUES,
    SEVERITY_WORDS,
    SYMPTOMS,
    UNCERTAINTY_WORDS,
    symptom_id,
)

ENGINE_VERSION = "rules-v3"
NEGATION_WINDOW_CHARS = 45  # how far back a negation cue may sit within the clause
HEDGE_WINDOW_BEFORE = 45
HEDGE_WINDOW_AFTER = 30
SEVERITY_WINDOW = 25
FUZZY_MIN_LEN = 6
MAX_MENTIONS = 100

_NUM = (r"(?:\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
        r"few|a few|several|couple of|a couple of)")
_UNIT = r"(?:minutes?|hours?|hrs?|days?|nights?|weeks?|months?|years?)"
_DURATION_PATTERNS = [
    rf"\bfor\s+(?:the\s+)?(?:last\s+|past\s+)?{_NUM}\s+{_UNIT}\b",
    rf"\b(?:last|past)\s+{_NUM}\s+{_UNIT}\b",
    rf"\b{_NUM}\s+{_UNIT}\s+ago\b",
    r"\bsince\s+(?:yesterday|today|this\s+morning|this\s+evening|last\s+night|morning|"
    r"last\s+week|last\s+month|last\s+year|childhood|birth|\w+day|\d+\s+\w+)\b",
    r"\bfrom\s+(?:yesterday|last\s+night|last\s+week|this\s+morning)\b",
    r"\b(?:yesterday|last\s+night|this\s+morning)\b",
]
_FREQUENCY_PATTERN = (
    r"\b(?:every\s+(?:day|night|morning|evening|week|month|hour|few\s+\w+)|daily|nightly|weekly|"
    r"(?:once|twice|thrice|\d+\s+times|two\s+times|three\s+times)\s+(?:a|an|per|each|every)\s+"
    r"(?:day|night|week|month|hour)|often|frequently|occasionally|constantly|all\s+the\s+time|"
    r"on\s+and\s+off|comes\s+and\s+goes|again\s+and\s+again|at\s+times|now\s+and\s+then|sometimes)\b"
)
_TIMING_PATTERN = (
    r"\b(?:at\s+night|in\s+the\s+(?:morning|evening|afternoon|night)|at\s+(?:bedtime|midnight|noon)|"
    r"early\s+morning|during\s+the\s+(?:day|night)|when\s+i\s+wake\s+up|before\s+(?:meals|bed|eating))\b"
)
_TRIGGER_HEAD = (
    r"(?:when|while|whenever|after|during|on|upon)\s+(?:i\s+)?(?:am\s+)?"
    r"(?:walking|climbing|running|exercising|exercise|eating|drinking|coughing|lying|bending|standing|"
    r"sitting|sleeping|swallowing|urinating|breathing|lifting|exertion|meals|food|stress|stairs|"
    r"walk|climb|run|eat|drink|cough|lie|bend|stand|sit|swallow|urinate|lift|exert\w*)"
)
_TRIGGER_TAIL = r"(?:\s+(?!and\b|but\b|or\b|for\b|since\b|i\b|it\b|so\b)[a-z]+){0,2}"
_TRIGGER_PATTERN = rf"\b{_TRIGGER_HEAD}\b{_TRIGGER_TAIL}"

_CLAUSE_BREAK = re.compile(
    r"[.;!?\n]|\bbut\b|\bhowever\b|\balthough\b|,\s*(?=(?:i|the|my|it)\b)", re.IGNORECASE)
# Context uses a slightly finer split so "I had fever last week and now I have a cough" separates.
_CTX_BREAK = re.compile(
    r"[.;!?\n]|\bbut\b|\bhowever\b|\balthough\b|\bnow\b|,\s*(?=i\b)|\band\s+(?=(?:i|he|she|my)\b)",
    re.IGNORECASE)
_SENTENCE_BREAK = re.compile(r"[.;!?\n]+")

_HISTORICAL = re.compile(
    r"\blast\s+(?:week|month|year|weekend|winter|summer|monsoon)\b|"
    r"\blast\s+(?:mon|tues|wednes|thurs|fri|satur|sun)day\b|"
    rf"\b{_NUM}\s+(?:days?|weeks?|months?|years?)\s+ago\b|"
    r"\b(?:previously|in the past|used to|history of|years back|as a child|childhood|"
    r"when i was (?:a )?(?:child|kid|young|little)|recovered|went away|got better|cleared up|"
    r"was cured|has gone|have gone)\b", re.IGNORECASE)
# Words that show the problem is still going on, overriding a historical cue in the same clause.
_ONGOING = re.compile(r"\b(?:still|currently|today|right now|at the moment|ongoing|since|again)\b",
                      re.IGNORECASE)
_THIRD_PARTY = re.compile(
    r"\b(?:my|our|his|her|their)\s+(?:mother|mom|mum|father|dad|wife|husband|son|daughter|child|children|"
    r"kid|kids|baby|brother|sister|grandmother|grandfather|grandma|grandpa|friend|colleague|"
    r"neighbou?r|uncle|aunt|cousin|partner|boyfriend|girlfriend|mother-in-law|father-in-law)\b|"
    # a parent named without "my": "Mum has a cough" (but not "Mum, I have a cough")
    r"\b(?:mum|mom|mummy|mommy|dad|daddy|papa)\s+(?:has|had|is|was)\b|"
    r"\b(?:he|she)\b", re.IGNORECASE)
_FIRST_PERSON = re.compile(r"\b(?:i|i'm|i've|i'd|i'll|me|myself)\b", re.IGNORECASE)
_FIRST_PERSON_OWN = re.compile(r"\b(?:my|me)\b", re.IGNORECASE)
_HEDGES = re.compile(
    r"\b(?:i think|i guess|i suppose|i suspect|maybe|might|may be|perhaps|possibly|probably|"
    r"not sure|not certain|unsure|could be|seems? like|don't know if|do not know if)\b", re.IGNORECASE)


def _phrase_regex(phrase: str) -> re.Pattern:
    body = r"\s+".join(re.escape(p) for p in phrase.split())
    return re.compile(rf"(?<![\w'-]){body}(?![\w-])", re.IGNORECASE)


def normalize(text: str) -> str:
    """Unicode-normalise and unify apostrophes/spaces WITHOUT changing the words."""
    text = unicodedata.normalize("NFC", text or "")
    text = text.replace("’", "'").replace("‘", "'").replace(" ", " ")
    return text


# ---------- how far a negation reaches ----------
# A negation applies to what follows it only until the sentence turns to something else.
_NEGATION_END = re.compile(
    # words that introduce what the patient DOES have, or the reason for something
    r"\b(?:just|only|because|due\s+to|owing\s+to|except|apart\s+from|other\s+than)\b|"
    # a new statement: "no fever, there is chest pain" / "no fever and my chest hurts"
    r",\s*(?=(?:there\s+is|there's|have|having|now|also)\b)|"
    r"\band\s+(?=(?:i|my|there|have|having|feel|feeling|got|now|also)\b)", re.IGNORECASE)

# "not" that describes an activity or general state, not the symptom named afterwards.
_NOT_A_SYMPTOM_DENIAL = re.compile(
    r"(?:\bnot|\bnever|n't)\s+(?:been\s+|really\s+)?(?:able\s+to\s+)?(?:get(?:ting)?\s+(?:any\s+)?)?"
    r"(?:sleep(?:ing)?|slept|eat(?:ing|en)?|walk(?:ing)?|work(?:ing)?|stand(?:ing)?|mov(?:e|ing)|rest(?:ing)?)\b|"
    r"(?:\bnot|n't)\s+(?:been\s+)?(?:feel(?:ing)?\s+|doing\s+|getting\s+)?(?:very\s+|any\s+)?"
    r"(?:well|good|fine|okay|ok|better)\b|"
    r"\bno\s+(?:relief|improvement|sleep|doubt|idea|wonder)\b|"
    # "not felt any relief from the chest pain": the pain is still there
    r"(?:\bnot|n't)\s+(?:been\s+)?(?:feel(?:ing)?|felt|had|having|got(?:ten)?|getting|seen)\s+(?:any\s+)?"
    r"(?:relief|improvement|difference)\b|"
    # "never had such chest pain" says it is happening now
    r"\bnever\s+(?:had|felt|experienced)\s+(?:such|this)\b", re.IGNORECASE)


def _clause_prefix(text: str, start: int) -> str:
    """Text from the start of the clause containing `start` up to `start`."""
    prefix = text[max(0, start - 200):start]
    breaks = list(_CLAUSE_BREAK.finditer(prefix))
    if breaks:
        prefix = prefix[breaks[-1].end():]
    return prefix[-NEGATION_WINDOW_CHARS:]


# "I don't feel (any) chest pain" / "I haven't felt any pain": only DIRECTLY before the symptom, so that
# "I don't feel well, chest pain" or "I don't know why I have chest pain" stay reported. "can't feel" is left
# alone: it can be the symptom itself.
_NOT_FELT = re.compile(
    r"\b(?:don't|do\s+not|doesn't|does\s+not|didn't|did\s+not|haven't|have\s+not|hasn't|has\s+not|not)\s+"
    r"(?:been\s+)?(?:feel(?:ing)?|felt|experienc(?:e|ed|ing)|notic(?:e|ed|ing))\s+(?:any\s+)?"
    r"(?:(?:severe|sharp|real)\s+)?$", re.IGNORECASE)
# ...and with these in the same sentence it may only be denied for some of the time.
_ONLY_SOMETIMES = re.compile(r"\b(?:when|unless|until|only|except|while|at\s+rest|like\s+(?:this|that|before))\b",
                             re.IGNORECASE)
_NEGATION_RES = [*(_phrase_regex(c) for c in NEGATION_CUES), _NOT_FELT]
# "not sure" / "not certain" express uncertainty, not denial.
_NOT_NEGATION = re.compile(r"\bnot\s+(?:sure|certain)\b", re.IGNORECASE)


# "have not taken azithromycin" denies a MEDICINE, not the symptom that follows it
# ("..., the cough has been for three days"). Such phrases are not symptom negation.
_MEDICINE_NEGATION = re.compile(
    r"\b(?:not|never|no|haven't|have\s+not|hasn't|has\s+not|didn't|did\s+not|don't|do\s+not|doesn't|"
    r"does\s+not)\s+(?:yet\s+|been\s+|really\s+)?"
    r"(?:taken|take|taking|took|started|start|starting|using|use|used|given|finished|applied|"
    r"swallowed)\b", re.IGNORECASE)


# Symptom names that contain a negation word ("no appetite", "no energy"): that "no" is part of
# the symptom and does not deny whatever is mentioned next.
_SELF_NEGATING = [_phrase_regex(p) for phrases in SYMPTOMS.values() for p in phrases
                  if any(r.search(p) for r in _NEGATION_RES)]

# ---------- when the wording is unclear, keep the symptom ----------
# A symptom is removed (denied / past / another person's) only when the wording is clear. Otherwise it
# stays, marked "uncertain", so it still counts for urgency and routing and staff are asked to check.
_SYMPTOM_ALT = "|".join(sorted((re.escape(p) for phrases in SYMPTOMS.values() for p in phrases),
                               key=len, reverse=True))
# What may follow "chest pain is not there" without casting doubt on it: nothing, or a complete short
# statement about ANOTHER symptom ("cough yes.", "I have a cough.").
# Red-flag and unlocated "pain" words never count as "some other symptom": they may be the denied one again.
_OTHER_ALT = "|".join(sorted(
    (re.escape(p) for term, phrases in SYMPTOMS.items() for p in phrases
     if term not in ("chest pain", "breathing difficulty", "fainting", "pain (location not stated)")),
    key=len, reverse=True))
_A_SYMPTOM = r"(?:(?:a|an|some|mild|slight|little|bad|severe|dry|wet)\s+)*(?:" + _OTHER_ALT + r")(?![\w-])"
_HOW_LONG = (r"(?:\s+(?:since\s+(?:yesterday|today|morning|this\s+morning|last\s+night|last\s+week)|"
             r"(?:for|since)\s+(?:\d+|a|a\s+few|few|one|two|three|four|five)\s+(?:hours?|days?|weeks?)))?")
_OTHER_ANSWER = re.compile(
    r"(?:i\s+(?:also\s+)?(?:have\s+got|have|am\s+having|got)\s+)?" + _A_SYMPTOM + r"(?:\s+and\s+" + _A_SYMPTOM + r")*"
    + _HOW_LONG + r"(?:\s*\??\s*(?:yes|no))?\s*(?:[.;,!\n]|$)", re.IGNORECASE)
# Negation said AFTER the symptom.
_DENIED_AFTER = re.compile(
    r"\s+(?:is\s+|are\s+)?(?:not\s+there|not\s+present|absent)(?:\s+(?:now|anymore|at\s+all))?\b", re.IGNORECASE)
# "<symptom> is gone" / "<symptom>, it is gone now": only directly after the symptom it describes.
_GONE_AFTER = re.compile(
    r"\s*,?\s*(?:it\s+is|it's|is)\s+(?:now\s+)?gone(?:\s+(?:now|away|completely))?\b"
    r"(?!\s+(?:up|down|to|worse|cold|numb))", re.IGNORECASE)
# The short answer form "Fever no, cough yes": only when the symptom itself opens the statement, so
# that "I have chest pain no." (a tag question in some speech) stays a reported symptom.
_ANSWER_NO = re.compile(r"\s+no(?=\s*(?:[.;,!\n]|$))", re.IGNORECASE)
# The question-and-answer form "Chest pain? No." (symptom opening the statement).
_ASKED_NO = re.compile(r"\s*\?\s*(?:no|nope)(?=\s*(?:[.;,!\n]|$))", re.IGNORECASE)
_ANSWER_YES = re.compile(r"\s+yes(?=\s*(?:[.;,!\n]|$))", re.IGNORECASE)
_OPENS_STATEMENT = re.compile(r"(?:^|[.,;!?\n])\s*$")
# "Fever no, ..." at the start of the text before a symptom: that "no" belongs to the fever.
_ANSWERED_SYMPTOM = re.compile(r"\s*(?:" + _SYMPTOM_ALT + r")\s+no\s*,", re.IGNORECASE)
_NEVER = re.compile(r"\bnever\b", re.IGNORECASE)
_LIKE_THIS = re.compile(r"\blike\s+(?:this|that)\b", re.IGNORECASE)
_OR = re.compile(r"\b(?:or|nor)\b", re.IGNORECASE)
# Said after a past or finished symptom: it has returned.
_RECURS = re.compile(
    r"\b(?:came|comes|coming|come)\s+back\b|\breturn(?:s|ed|ing)?\b|\b(?:started|starts|starting)\s+again\b|"
    r"\bback\s+again\b", re.IGNORECASE)
# Said after another person's symptom: the patient has it as well.
_OWN_CLAIM = re.compile(
    r"\bi\s+(?:too|also)\s+(?:have\s+(?:it|this|that|the\s+same)|do|am|got)\b|\bme\s+(?:too|also)\b|"
    r"\bso\s+do\s+i\b|\bsame\s+(?:with|for|to)\s+me\b|"
    r"\bi\s+(?:have|am\s+having|got|get|caught)\s+(?:it|this|that|the\s+same)\b", re.IGNORECASE)
# Said after another person's (denied or present) symptom: the PATIENT has it.
_BUT_I_DO = re.compile(r"[^.?!;\n]*?\bbut\s+i\s+(?:do|have|am|have\s+it|do\s+have\s+it)\s*(?=[.,;!\n]|$)",
                       re.IGNORECASE)
AFTER_WINDOW = 150  # how far after a symptom to look for "it came back" / "I have it too"


def _nothing_qualifies(rest: str) -> bool:
    """True if EVERY statement that follows is a plain statement about some other symptom. Anything the rules
    cannot read that way ("actually it is there", "it is crushing now") keeps the denial in doubt."""
    rest = rest.lstrip(" \t\r\n.,;!")
    while rest:
        m = _OTHER_ANSWER.match(rest)
        if not m:
            return False
        rest = rest[m.end():].lstrip(" \t\r\n.,;!")
    return True


# "The doctor asked if my face was drooping and I said no." A question repeated by the patient, with a bare "no".
_ASKED_IF = re.compile(r"\basked\s+(?:(?:me|us|him|her|(?:my|our)\s+\w+)\s+)?(?:if|whether)\b[^.?!;\n]*$", re.IGNORECASE)
_SAID_NO = re.compile(
    r"[^.?!;\n]*?\b(?:i|he|she)\s+(?:said|answered|replied|told\s+(?:him|her|them))\s+(?:no|nope)\b"
    r"(?=\s*(?:[.!]|\n|$))", re.IGNORECASE)


def asked_and_answered_no(text: str, start: int, end: int) -> bool:
    """Clearly a question that was answered "no", with nothing afterwards that could take it back."""
    if not _ASKED_IF.search(text[max(0, start - 200):start]):
        return False
    answer = _SAID_NO.match(text, end)
    return bool(answer) and _nothing_qualifies(text[answer.end():])


def negation_of(text: str, start: int, end: int | None = None) -> str | None:
    """"denied", "unclear" (may or may not be denied) or None, for the symptom at text[start:end]."""
    if end is not None:
        if asked_and_answered_no(text, start, end):
            return "denied"
        if _ANSWER_YES.match(text, end):
            return None
        after = _DENIED_AFTER.match(text, end)
        if not after and _OPENS_STATEMENT.search(text[:start]):
            after = _ANSWER_NO.match(text, end) or _ASKED_NO.match(text, end)
        if after:
            return "denied" if _nothing_qualifies(text[after.end():]) else "unclear"
    prefix = _clause_prefix(text, start)
    for ignored in (_NOT_NEGATION, _MEDICINE_NEGATION, _NOT_A_SYMPTOM_DENIAL, *_SELF_NEGATING):
        prefix = ignored.sub(" ", prefix)
    ends = list(_NEGATION_END.finditer(prefix))
    if ends:
        prefix = prefix[ends[-1].end():]
    answered = _ANSWERED_SYMPTOM.match(prefix)
    if answered:
        prefix = prefix[answered.end():]
    cues = [m for r in _NEGATION_RES for m in r.finditer(prefix)]
    if not cues:
        return None
    if end is None:
        return "denied"
    cue = max(cues, key=lambda m: m.start())
    sentence = _sentence_around(text, start, end)
    if _NOT_FELT.search(prefix) and _ONLY_SOMETIMES.search(sentence):
        return "unclear"
    # "No fever, chest pain": across a comma, only an "or"/"nor" list is clearly all denied.
    if "," in prefix[cue.end():] and not _OR.search(sentence):
        return "unclear"
    if _NEVER.match(cue.group(0)) and _LIKE_THIS.search(sentence):
        return "unclear"  # "never had chest pain like this"
    return "denied"


def is_negated(text: str, start: int, end: int | None = None) -> bool:
    """Is the symptom at text[start:end] clearly denied?"""
    return negation_of(text, start, end) == "denied"


def find_phrase(text: str, phrase: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in _phrase_regex(phrase).finditer(text)]


def _sentence_around(text: str, start: int, end: int) -> str:
    left = max(text.rfind(c, 0, start) for c in ".!?\n")
    right_candidates = [i for i in (text.find(c, end) for c in ".!?\n") if i != -1]
    right = min(right_candidates) + 1 if right_candidates else len(text)
    return text[left + 1:right].strip()


@dataclass
class Evidence:
    text: str  # exact words from the source
    start: int
    end: int
    shared: bool = False  # attribute found in a clause that names several symptoms


@dataclass
class SymptomMention:
    term: str
    evidence: Evidence
    negated: bool
    symptom_id: str = ""
    external_codes: dict = field(default_factory=dict)
    # current | uncertain | negated | historical | third_party
    status: str = "current"
    subject: str = "self"  # self | third_party
    match_type: str = "exact"  # exact | fuzzy
    matched_phrase: str = ""  # the vocabulary phrase that matched
    cues: list[Evidence] = field(default_factory=list)  # words that decided the status
    attributes: dict = field(default_factory=dict)  # severity/duration/frequency/timing/triggers
    review_required: bool = False
    review_status: str = "unreviewed"
    needs_check: bool = False  # wording unclear: kept as a symptom, staff should read the original


@dataclass
class Context:
    status: str
    subject: str
    negated: bool
    uncertain: bool
    historical: bool
    cues: list[Evidence]
    unclear: bool = False


@dataclass
class Extraction:
    reported: list[SymptomMention] = field(default_factory=list)  # current or uncertain, about the patient
    denied: list[SymptomMention] = field(default_factory=list)
    historical: list[SymptomMention] = field(default_factory=list)
    third_party: list[SymptomMention] = field(default_factory=list)
    mentions: list[SymptomMention] = field(default_factory=list)  # every occurrence, in text order
    durations: list[Evidence] = field(default_factory=list)
    severity: list[Evidence] = field(default_factory=list)
    uncertainty: list[Evidence] = field(default_factory=list)
    medication_mentions: list[str] = field(default_factory=list)
    allergy_mentions: list[str] = field(default_factory=list)
    unmatched: list[Evidence] = field(default_factory=list)  # patient text with no recognised symptom
    missing: list[str] = field(default_factory=list)
    health_related: bool = False
    review_required: bool = True
    review_reasons: list[str] = field(default_factory=list)
    engine_version: str = ENGINE_VERSION
    lexicon_version: str = LEXICON_VERSION

    def to_dict(self) -> dict:
        return asdict(self)


# ---------- context ----------

def _clause_bounds(text: str, start: int, end: int) -> tuple[int, int]:
    lo = max(0, start - 300)
    left = lo
    for m in _CTX_BREAK.finditer(text, lo, start):
        left = m.end()
    right = min(len(text), end + 300)
    m = _CTX_BREAK.search(text, end, right)
    if m:
        right = m.start()
    return left, right


def _ev(text: str, base: int, m: re.Match) -> Evidence:
    return Evidence(text[base + m.start():base + m.end()], base + m.start(), base + m.end())


def classify_context(text: str, start: int, end: int) -> Context:
    """Decide whether the words at text[start:end] describe a present symptom of the patient."""
    cl_start, cl_end = _clause_bounds(text, start, end)
    whole = text[cl_start:cl_end]
    cues: list[Evidence] = []

    denial = negation_of(text, start, end)
    negated, unclear = denial == "denied", denial == "unclear"
    later = text[end:end + AFTER_WINDOW]

    subject = "self"
    prefix = text[cl_start:start]
    third = list(_THIRD_PARTY.finditer(prefix))
    if third:
        first_person = list(_FIRST_PERSON.finditer(prefix))
        if not first_person or third[-1].start() > first_person[-1].start():
            if _BUT_I_DO.match(later):
                negated, unclear = False, False  # "my father does not have chest pain, but I do"
            elif _OWN_CLAIM.search(later):
                unclear = True  # "dad had chest pain, I too have it"
            else:
                subject = "third_party"
                cues.append(_ev(text, cl_start, third[-1]))

    historical = False
    hist = _HISTORICAL.search(whole)
    if hist and not _ONGOING.search(whole):
        if _RECURS.search(later):
            unclear = True
        else:
            historical = True
            cues.append(_ev(text, cl_start, hist))
    elif gone := _GONE_AFTER.match(text, end):
        if _nothing_qualifies(text[gone.end():]):
            historical = True
            cues.append(Evidence(gone.group(0).strip(" ,"), gone.start(), gone.end()))
        else:
            unclear = True  # "the pain is gone. It came back again."

    uncertain = False
    h_lo = max(cl_start, start - HEDGE_WINDOW_BEFORE)
    h_hi = min(cl_end, end + HEDGE_WINDOW_AFTER)
    hedge = _HEDGES.search(text, h_lo, h_hi)
    if hedge:
        uncertain = True
        cues.append(Evidence(hedge.group(0), hedge.start(), hedge.end()))

    if negated:
        status = "negated"
    elif subject == "third_party":
        status = "third_party"
    elif historical:
        status = "historical"
    elif uncertain or unclear:
        status = "uncertain"
    else:
        status = "current"
    return Context(status, subject, negated, uncertain, historical, cues,
                   unclear=unclear and status == "uncertain")


def has_health_cue(text: str) -> bool:
    low = normalize(text).lower()
    return any(find_phrase(low, w) for w in HEALTH_CUES)


# ---------- matching ----------

def _osa_distance(a: str, b: str) -> int:
    """Edit distance counting insert/delete/substitute/adjacent-swap as one edit each."""
    la, lb = len(a), len(b)
    d = [[0] * (lb + 1) for _ in range(la + 1)]
    for i in range(la + 1):
        d[i][0] = i
    for j in range(lb + 1):
        d[0][j] = j
    for i in range(1, la + 1):
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[la][lb]


_ALL_VOCAB_WORDS = {w.lower() for phrases in SYMPTOMS.values() for p in phrases for w in p.split()}
# Single-word vocabulary entries long enough that one typo cannot turn another real word into them.
_FUZZY_TARGETS: dict[str, tuple[str, str]] = {
    p.lower(): (term, p) for term, phrases in SYMPTOMS.items() for p in phrases
    if " " not in p and "-" not in p and "'" not in p and len(p) >= FUZZY_MIN_LEN
}
_TOKEN = re.compile(r"(?<![\w'-])[A-Za-z]{%d,}(?![\w'-])" % FUZZY_MIN_LEN)


def _fuzzy_target(token: str) -> tuple[str, str] | None:
    low = token.lower()
    if low in _ALL_VOCAB_WORDS or low in FUZZY_STOPWORDS:
        return None
    hits: dict[str, tuple[str, str]] = {}
    for cand, (term, phrase) in _FUZZY_TARGETS.items():
        if cand[0] != low[0] or abs(len(cand) - len(low)) > 1:
            continue
        if _osa_distance(low, cand) == 1:
            hits[term] = (term, phrase)
    # Two different symptoms equally close = ambiguous: do not guess.
    return next(iter(hits.values())) if len(hits) == 1 else None


def _non_overlapping(matches: list[tuple[int, int, str, str, str]]) -> list[tuple[int, int, str, str, str]]:
    """Prefer longer, more specific phrases ("chest pain" over "pain"); exact beats fuzzy."""
    chosen: list[tuple[int, int, str, str, str]] = []
    for m in sorted(matches, key=lambda m: (m[4] == "fuzzy", -(m[1] - m[0]), m[0])):
        if all(m[1] <= c[0] or m[0] >= c[1] for c in chosen):
            chosen.append(m)
    return sorted(chosen)


def _simple(text: str, words: list[str]) -> list[Evidence]:
    found = [(s, e) for w in words for s, e in find_phrase(text, w)]
    out, last_end = [], -1
    for s, e in sorted(found, key=lambda x: (x[0], -(x[1] - x[0]))):
        if s >= last_end:
            out.append(Evidence(text[s:e], s, e))
            last_end = e
    return out


def _regex_evidence(text: str, patterns: list[str], lo: int = 0, hi: int | None = None) -> list[Evidence]:
    hi = len(text) if hi is None else hi
    found = [(m.start(), m.end()) for p in patterns for m in re.finditer(p, text[lo:hi], re.IGNORECASE)]
    out, last_end = [], -1
    for s, e in sorted(found, key=lambda x: (x[0], -(x[1] - x[0]))):
        if s >= last_end:
            out.append(Evidence(text[lo + s:lo + e], lo + s, lo + e))
            last_end = e
    return out


def _attach_attributes(text: str, mentions: list[SymptomMention]) -> None:
    """Link severity/duration/frequency/timing/triggers that sit in the SAME clause.

    Nothing outside the clause is attached, and when a clause names several symptoms the
    clause-level details are marked `shared` so staff know they may not apply to each one.
    """
    spans = [(m.evidence.start, m.evidence.end) for m in mentions]
    for m in mentions:
        cl_start, cl_end = _clause_bounds(text, m.evidence.start, m.evidence.end)
        in_clause = [s for s in spans if cl_start <= s[0] < cl_end]
        shared = len(in_clause) > 1
        attrs: dict = {}

        best = None
        for ev in _simple(text[cl_start:cl_end], SEVERITY_WORDS):
            s, e = cl_start + ev.start, cl_start + ev.end
            if any(a <= s < b or a < e <= b for a, b in spans):
                continue  # part of a symptom's own name, e.g. "high" in "high temperature"
            gap = s - m.evidence.end if s >= m.evidence.end else m.evidence.start - e
            if gap > SEVERITY_WINDOW:
                continue
            lo, hi = sorted((s, m.evidence.start))
            if any(lo < o[0] < hi or lo < o[1] < hi for o in in_clause if o != (m.evidence.start, m.evidence.end)):
                continue  # another symptom sits between them: it belongs to that one
            if best is None or gap < best[0]:
                best = (gap, Evidence(ev.text, s, e))
        if best:
            attrs["severity"] = asdict(best[1])

        for key, patterns in (("duration", _DURATION_PATTERNS), ("frequency", [_FREQUENCY_PATTERN]),
                              ("timing", [_TIMING_PATTERN])):
            evs = _regex_evidence(text, patterns, cl_start, cl_end)
            if evs:
                attrs[key] = asdict(Evidence(evs[0].text, evs[0].start, evs[0].end, shared))
        trig = _regex_evidence(text, [_TRIGGER_PATTERN], cl_start, cl_end)
        if trig:
            attrs["triggers"] = [asdict(Evidence(t.text, t.start, t.end, shared)) for t in trig]
        m.attributes = attrs


def extract(source_text: str) -> Extraction:
    text = normalize(source_text)
    result = Extraction()

    raw: list[tuple[int, int, str, str, str]] = [
        (s, e, term, p, "exact") for term, phrases in SYMPTOMS.items() for p in phrases
        for s, e in find_phrase(text, p)]
    for m in _TOKEN.finditer(text):
        target = _fuzzy_target(m.group(0))
        if target:
            raw.append((m.start(), m.end(), target[0], target[1], "fuzzy"))

    for s, e, term, phrase, match_type in _non_overlapping(raw)[:MAX_MENTIONS]:
        ctx = classify_context(text, s, e)
        mention = SymptomMention(
            term=term, evidence=Evidence(text[s:e], s, e), negated=ctx.negated,
            symptom_id=symptom_id(term), external_codes=dict(EXTERNAL_CODES.get(term, {})),
            status=ctx.status, subject=ctx.subject, match_type=match_type, matched_phrase=phrase,
            cues=ctx.cues, needs_check=ctx.unclear,
            review_required=(match_type == "fuzzy" or ctx.status != "current"),
        )
        result.mentions.append(mention)
    _attach_attributes(text, result.mentions)

    buckets = {"current": result.reported, "uncertain": result.reported, "negated": result.denied,
               "historical": result.historical, "third_party": result.third_party}
    seen: set[tuple[str, str]] = set()
    for mention in result.mentions:
        bucket = buckets[mention.status]
        key = (id(bucket), mention.term)
        # "current" and "uncertain" share one list; first mention of a term wins its slot.
        if key not in seen:
            seen.add(key)
            bucket.append(mention)
    # A term both reported and denied stays "reported" (and visible as both) - staff decide.

    result.durations = _regex_evidence(text, _DURATION_PATTERNS)
    result.severity = [ev for ev in _simple(text, SEVERITY_WORDS)
                       if not any(m.evidence.start <= ev.start < m.evidence.end for m in result.mentions)]
    result.uncertainty = _simple(text, UNCERTAINTY_WORDS)
    result.medication_mentions = list(dict.fromkeys(
        _sentence_around(text, ev.start, ev.end) for ev in _simple(text, MEDICATION_WORDS)))
    result.allergy_mentions = list(dict.fromkeys(
        _sentence_around(text, ev.start, ev.end) for ev in _simple(text, ALLERGY_WORDS)))

    # Preserve patient text that produced no recognised symptom, verbatim, with positions.
    covered = [(mm.evidence.start, mm.evidence.end) for mm in result.mentions]
    pos = 0
    for brk in list(_SENTENCE_BREAK.finditer(text)) + [None]:
        seg_end = brk.start() if brk else len(text)
        seg = text[pos:seg_end]
        stripped = seg.strip()
        if stripped and not any(pos <= c[0] < seg_end for c in covered):
            lead = len(seg) - len(seg.lstrip())
            result.unmatched.append(Evidence(stripped, pos + lead, pos + lead + len(stripped)))
        pos = brk.end() if brk else len(text)

    result.health_related = bool(result.mentions) or has_health_cue(text)
    unrecognised = [u for u in result.unmatched
                    if has_health_cue(u.text) or _FIRST_PERSON_OWN.search(u.text)]

    if not result.reported:
        result.missing.append("No symptoms from the approved vocabulary were identified")
    if not result.durations:
        result.missing.append("How long it has been going on (duration)")
    if not result.severity:
        result.missing.append("How bad it is (severity)")
    if not result.medication_mentions:
        result.missing.append("Medicines being taken")
    if not result.allergy_mentions:
        result.missing.append("Allergies")

    reasons = result.review_reasons
    if any(m.match_type == "fuzzy" for m in result.mentions):
        reasons.append("A symptom was matched despite a spelling difference - check the wording.")
    if any(m.status == "uncertain" and not m.needs_check for m in result.mentions):
        reasons.append("The patient sounded unsure about a symptom.")
    if any(m.needs_check for m in result.mentions):
        reasons.append("The wording about a symptom was unclear (it may be denied, past or about someone "
                       "else). It is kept as reported - read the original text.")
    if result.third_party:
        reasons.append("A symptom was described for another person, not the patient.")
    if result.historical:
        reasons.append("A symptom was described as past, not current.")
    if unrecognised:
        reasons.append("Some health-related words were not recognised - read the original text.")
    if not result.mentions:
        reasons.append("No symptom from the approved vocabulary was found - read the original text.")
    return result


def summarize(ex: Extraction) -> str:
    """A plain summary in which every item is quoted from the patient's words."""
    q = lambda ev: f'"{ev.text}"'  # noqa: E731
    parts = []
    if ex.reported:
        parts.append("Reported: " + "; ".join(
            f"{m.term}{' (unclear - check)' if m.needs_check else ' (unsure)' if m.status == 'uncertain' else ''}"
            f" ({q(m.evidence)})"
            for m in ex.reported) + ".")
    else:
        parts.append("No symptoms from the approved vocabulary were identified.")
    if ex.denied:
        parts.append("Said they do NOT have: " + "; ".join(f"{m.term} ({q(m.evidence)})" for m in ex.denied) + ".")
    if ex.historical:
        parts.append("Described as in the PAST (not current): "
                     + "; ".join(f"{m.term} ({q(m.evidence)})" for m in ex.historical) + ".")
    if ex.third_party:
        parts.append("Described for ANOTHER PERSON: "
                     + "; ".join(f"{m.term} ({q(m.evidence)})" for m in ex.third_party) + ".")
    if ex.durations:
        parts.append("Time mentioned: " + ", ".join(q(d) for d in ex.durations) + ".")
    if ex.severity:
        parts.append("Severity words used: " + ", ".join(q(s) for s in ex.severity) + ".")
    if ex.uncertainty:
        parts.append("Patient expressed uncertainty: " + ", ".join(q(u) for u in ex.uncertainty) + ".")
    if ex.medication_mentions:
        parts.append("Medicine mentioned: " + " / ".join(f'"{m}"' for m in ex.medication_mentions) + ".")
    if ex.allergy_mentions:
        parts.append("Allergy mentioned: " + " / ".join(f'"{m}"' for m in ex.allergy_mentions) + ".")
    missing = [m for m in ex.missing if not m.startswith("No symptoms")]
    if missing:
        parts.append("Not mentioned: " + "; ".join(missing) + ".")
    parts.append("(Automatically extracted from the patient's own words. Not a diagnosis. "
                 "Requires staff review.)")
    return " ".join(parts)
