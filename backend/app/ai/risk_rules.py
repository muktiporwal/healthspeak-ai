"""PROVISIONAL self-harm, overdose / poisoning and other-person emergency rule. Deterministic: no model.

*** This is an engineering safeguard, NOT a clinically approved hospital policy and NOT a screening tool.
A hospital / clinical review of the wording, the categories and the escalation is required before any real
deployment. It will miss phrasings it has no pattern for, and it will sometimes escalate harmless text. ***

Each statement found is put in one category:

  current      first-person, now or recent                                  -> URGENT
  unclear      timing, intent or attribution cannot be told apart; also any
               possibly-current event about ANOTHER person                  -> URGENT, reason says why
  historical   clearly in the past, with no sign that it is back            -> staff note only
  negated      clearly denied                                               -> staff note only
  family_history  another person's condition, not said to be happening now  -> staff note only
  third_party  another person AND clearly past                              -> staff note only
  mention      a topic (a film about suicide, a prevention helpline)        -> staff note only

Anything not clearly in one of the note-only categories escalates. Nothing is ever discarded.

The Hindi / Urdu / Dogri phrases below are DRAFTS that no fluent speaker has reviewed. A native match is
treated as "unclear" (it escalates); negation in those languages is not interpreted by this rule.
"""

import re
import unicodedata
from dataclasses import dataclass

from app.ai import text_processing

RULE_VERSION = "provisional-risk-4"
SELF_HARM, OVERDOSE, EMERGENCY = "self_harm", "overdose", "emergency"
NOT_STATED = "not stated"  # nobody said who is affected
ESCALATING = frozenset({"current", "unclear"})


@dataclass(frozen=True)
class Finding:
    kind: str  # self_harm | overdose
    status: str  # current | unclear | historical | negated | third_party | mention
    about_other: bool = False
    native: bool = False  # matched by the unreviewed native-language phrase list
    person: str | None = None  # who is affected, when it is not the patient (a category, never a name)

    @property
    def escalates(self) -> bool:
        return self.status in ESCALATING


# ---------------------------------------------------------------- English cues

_SELF = re.compile(
    r"\b(?:(?:kill|killing|killed|hang|hanging|hanged)\s+(?:my\s?self|him\s?self|her\s?self|them\s?selves)|"
    r"(?:end|ending|ended|take|taking|took)\s+(?:my|this|his|her|their)\s+(?:own\s+)?life|end(?:ing)?\s+it\s+all|"
    r"(?:want|wants|wanted|wanting)\s+to\s+die|wish(?:ed)?\s+(?:i|he|she)\s+(?:was|were)\s+dead|"
    r"better\s+off\s+dead|(?:do\s+not|don't|dont|does\s+not|doesn't)\s+want\s+to\s+(?:live|be\s+alive|wake\s+up)|"
    r"no\s+reason\s+to\s+live|no\s+(?:point|use|purpose)\s+(?:in\s+|of\s+)?living|better\s+off\s+without\s+me|"
    r"(?:do\s+not|don't|dont)\s+want\s+to\s+be\s+(?:here|around)\s+any\s?more|want(?:ed)?\s+to\s+disappear|"
    r"(?:do\s+not|don't|dont)\s+feel\s+like\s+(?:living|being\s+alive)"
    r"(?!\s+(?:in|with|at|near)\s+(?!this\s+world|the\s+world))|"
    r"(?:no|not\s+any)\s+(?:point|meaning|use|purpose|sense)\s+(?:left\s+)?(?:in|of|to)\s+"
    r"(?:living|my\s+life|being\s+alive)|life\s+has\s+no\s+meaning|finish(?:ing)?\s+it\s+all|"
    r"wish(?:ed)?\s+(?:that\s+)?(?:i|he|she)\s+(?:didn't|did\s+not|wouldn't|would\s+not|never)\s+(?:wake|woke)|"
    r"(?:happy|happier|better)\s+without\s+me|"
    r"(?:want(?:ed)?|going|plan(?:ning)?)\s+to\s+end\s+(?:it|things)\b|"
    r"(?:want(?:ed)?\s+to|going\s+to|plan(?:ning)?\s+to|thinking\s+(?:of|about))\s+jump(?:ing)?\s+(?:off|from|"
    r"in\s+front\s+of)|suicid\w*|self[\s-]?harm\w*|slit(?:ting)?\s+(?:my|his|her)\s+wrists?)\b", re.I)
# "cut/hurt/burn myself" is often an accident, so it is read with its surroundings.
_SELF_INJURY = re.compile(
    r"\b(?:cut|cutting|hurt|hurting|harm|harmed|harming|burn|burned|burnt|burning)\s+"
    r"(?:my\s?self|him\s?self|her\s?self)\b|"
    r"\b(?:cutting|scratching\s+and\s+cutting)\s+(?:my|his|her)\s+(?:arms?|wrists?|thighs?|legs?|skin)\b|"
    r"\b(?:cut|slit)\s+(?:my|his|her)\s+(?:own\s+)?wrists?\b", re.I)
_ACCIDENT = re.compile(r"\b(?:while|when|accident\w*|by\s+mistake|playing|fell|falling|cooking|shaving|chopping|"
                       r"slipped|working|exercising|running|lifting|gardening)\b|"
                       r"\bon\s+(?:(?:a|some|the)\s+)?(?:(?:broken|piece\s+of|sharp)\s+)?(?:glass|metal|tin|wire|nail)\b",
                       re.I)
_INTENT = re.compile(r"\b(?:on\s+purpose|deliberately|intentionally|want\w*|going\s+to|plan\w*|to\s+feel|"
                     r"urge|thinking\s+(?:of|about)|thoughts?)\b", re.I)

_MEDS = r"(?:pills?|tablets?|capsules?|medicines?|medications?|meds|syrup|doses?|insulin|paracetamol|painkillers?)"
_TOOK = r"(?:took|take|takes|taken|taking|had|swallow\w*|ate|eaten|consumed|gave|given|drank|drunk)"
_OVERDOSE = re.compile(
    r"\b(?:over[\s-]?dos(?:e|ed|es|ing)|"
    rf"{_TOOK}\s+(?:him\s+|her\s+|my\s+\w+\s+)?(?:way\s+)?(?:too\s+(?:much|many)|a\s+lot\s+of|so\s+many|many|extra|"
    rf"\d{{2,}}|ten|twelve|fifteen|twenty|thirty|fifty)\s+(?:of\s+)?(?:(?:my|his|her|the)\s+)?(?:\w+\s+)?{_MEDS}|"
    rf"{_TOOK}\s+all\s+(?:of\s+)?(?:my|his|her|the|those)\s+(?:\w+\s+)?{_MEDS}|"
    rf"{_TOOK}\s+(?:the\s+|a\s+)?(?:whole|entire|full)\s+(?:bottle|strip|packet|pack|box)\s+of\s+(?:\w+\s+)?{_MEDS}|"
    rf"(?:twice|thrice|(?:two|three|four|five|six|ten|\d+)\s+times)\s+(?:my|the|his|her)\s+(?:\w+\s+)?{_MEDS}|"
    rf"how\s+many\s+{_MEDS}\s+(?:i|he|she)\s+(?:took|had|has\s+taken|have\s+taken)|"
    rf"handful\s+of\s+(?:\w+\s+)?{_MEDS}|"
    rf"(?:took|taken|swallow\w*|ate|eaten)\s+(?:my|his|her)\s+\w+'s\s+(?:\w+\s+){{0,3}}{_MEDS}|"
    r"(?:took|taken)\s+(?:it|them)\s+(?:twice|thrice|(?:two|three|four|five)\s+times)(?:\s+today)?\s+"
    r"(?:by\s+mistake|accidentally)|"
    r"(?:accidentally|mistakenly|by\s+mistake),?\s+(?:i\s+)?(?:took|taken)\s+(?:my|his|her|the)\s+(?:\w+\s+)?"
    rf"{_MEDS}\s+(?:twice|thrice|(?:two|three|four|five)\s+times)|"
    rf"(?:took|taken)\s+(?:my|his|her|the)\s+(?:\w+\s+)?{_MEDS}\s+(?:twice|thrice|(?:two|three|four|five)\s+times)"
    r"(?:\s+today)?\s+(?:by\s+mistake|accidentally)|"
    rf"(?:double|triple|extra)\s+(?:the\s+)?(?:dose|{_MEDS})|"
    r"(?:more|higher)(?:\s+\w+){0,3}?\s+than\s+(?:was\s+|what\s+was\s+)?(?:(?:the\s+)?(?:doctor\s+)?"
    r"(?:prescribed|recommended|advised|told)|i\s+(?:should|was\s+(?:told|supposed))|(?:my|the)\s+prescri\w+)|"
    r"(?<!food )(?<!blood )poison(?:ed|ing)?(?!\s+ivy)|"
    rf"(?:drank|drunk|swallow\w*|ate|eaten|consumed|had)\s+(?:some\s+|the\s+|a\s+)?(?:pesticide|insecticide|"
    r"rat\s+killer|bleach|phenyl|kerosene|acid|detergent|sanitis?z?er))\b", re.I)

# ---------------------------------------------------------------- context

_SENTENCE = re.compile(r"[^.!?;\n।۔؟]+[.!?;\n।۔؟]*")
_CLAUSE_BREAK = re.compile(r"[,:]|\b(?:but|however|although|though|and\s+(?:now|i|he|she))\b", re.I)
# Only these words may stand between "not / never / no" and the cue for the denial to count as clear.
_NEGATED = re.compile(
    r"\b(?:not|never|no|don't|dont|didn't|didnt|haven't|havent|hasn't|isn't|wasn't|doesn't|without|denies)\b"
    r"(?:\s+(?:any|ever|been|being|thinking|think|thought|thoughts|of|about|trying|tried|try|want|wanted|to|"
    r"feel|feeling|have|had|having|planning|plan|plans|going|a|an|the|attempted|attempt|attempting|take|taken|"
    r"took|taking|intention|intentions|desire|urge|history|am|i|do|did|was|she|he|has|is))*\s*$", re.I)
# After a denial, these mean it may not be a denial after all.
_DENIAL_DOUBT = re.compile(r"\b(?:but|however|although|except|until|before|so\s+much|this\s+much|like\s+this|"
                           r"more\s+than|anymore\s+than|yet)\b", re.I)
_HISTORICAL = re.compile(
    r"\b(?:(?:\d+|a|one|two|three|four|five|six|seven|eight|nine|ten|few|many|several|some)\s+"
    r"(?:years?|months)\s+(?:ago|back)|years?\s+ago|long\s+(?:time\s+)?ago|last\s+year|in\s+(?:19|20)\d\d|"
    r"when\s+i\s+was\s+(?:young\w*|little|a\s+(?:child|kid|teenager|student)|\d+)|as\s+a\s+(?:child|teenager)|"
    r"in\s+the\s+past|used\s+to|previously|history\s+of)\b", re.I)
_PRESENT = re.compile(
    r"\b(?:now|again|still|today|tonight|yesterday|last\s+night|this\s+(?:morning|week|evening|afternoon)|"
    r"recently|lately|these\s+days|currently|since|just|(?:are|is|have|has|came|come|coming)\s+back|returned)\b",
    re.I)
_NOT_PRESENT = re.compile(r"\b(?:not|no)\s+(?:now|any\s?more|longer|today|recently)\b", re.I)
_UNSURE = re.compile(r"\b(?:maybe|perhaps|not\s+sure|don't\s+know|dont\s+know|i\s+think|might|may\s+have|"
                     r"sometimes|once|last\s+(?:week|month)|weeks?\s+ago|a\s+while\s+(?:ago|back))\b", re.I)
_CONTRAST = re.compile(r"\b(?:but|however|although|though)\b", re.I)
_TOPIC_BEFORE = re.compile(r"\b(?:movie|film|book|show|series|news|article|song|documentary|essay|story|lesson|"
                           r"lecture|poster)\s+(?:\w+\s+){0,2}(?:about|on|of)\s+(?:a\s+|the\s+)?$", re.I)
_TOPIC_AFTER = re.compile(r"^\s*(?:prevention|awareness|helpline|help\s+line|squad|bomb\w*|movie|film|rates?|"
                          r"statistics)\b", re.I)
# One list of family words: used to see that it is someone else AND to say who.
_PARENT = r"mother|father|mom|mum|dad|mummy|mommy|daddy|papa"
_OTHER_PERSON = re.compile(
    rf"\b(?:(?:my|our|a|his|her)\s+(?:\w+\s+)?(?:friend|son|daughter|child|kid|baby|{_PARENT}|"
    r"brother|sister|wife|husband|partner|uncle|aunt|aunty|cousin|neighbou?r|roommate|colleague|classmate|"
    r"grandmother|grandfather|grandma|grandpa|relative|parents?)|he|she|they|someone|somebody|"
    rf"{_PARENT})\b", re.I)
_FIRST_PERSON = re.compile(r"\b(?:i|i'm|i've|i'd|myself)\b", re.I)
_OWN_OBJECT = re.compile(r"\bmy\s?self\b|\bmy\s+(?:own\s+)?(?:life|wrists?)\b", re.I)
_OTHER_OBJECT = re.compile(r"\b(?:him\s?self|her\s?self|them\s?selves|(?:his|her|their)\s+(?:own\s+)?(?:life|"
                           r"wrists?))\b", re.I)
# Ordinary regular medicines ("takes many medicines for his heart") are not an overdose. Narrow on purpose: a
# present-tense "take(s) many", AND a named long-term condition or a prescription, AND nothing sudden.
_ROUTINE_CUE = re.compile(r"^(?:take|takes|taking)\s+(?:many|a\s+lot\s+of|so\s+many)\b", re.I)
_ROUTINE_WHY = re.compile(
    r"\bfor\s+(?:(?:his|her|my|their|the|a)\s+)?(?:heart|blood\s+pressure|bp|sugar|diabetes|thyroid|"
    r"cholesterol|kidneys?|liver|asthma|arthritis|epilepsy)\b|\bas\s+prescribed\b|\bprescribed\s+by\b|"
    r"\bdoctor\s+(?:has\s+)?(?:prescribed|given|advised)\b", re.I)
_ACUTE = re.compile(r"\b(?:at\s+once|together|just|by\s+mistake|accident\w*|all\s+of|today|tonight|yesterday|"
                    r"last\s+night|this\s+(?:morning|evening)|extra|too\s+(?:many|much)|to\s+die|sleeping)\b", re.I)

# Signs that are an emergency whoever has them: face drooping, sudden speech trouble, severe bleeding.
# PROVISIONAL wording lists, not a stroke or bleeding assessment.
_LINK = (r"(?:\s+(?:is|are|am|has|have|had|was|were|been|being|looks?|sounds?|went|gone|goes|become|became|turned|"
         r"suddenly|now|started|to|very|all|only))*\s+")
_PART = r"(?:face|mouth|smile|lips?|cheeks?|eyelids?)"
_PARTS = rf"{_PART}(?:\s+and\s+(?:(?:the|my|his|her)\s+)?{_PART})?"
_FACE = (rf"{_PARTS}{_LINK}(?:crooked|droop(?:s|ed|ing|y)?|lopsided|twisted|slanted|sagging|sagged|sags|"
         r"hanging\s+(?:down|low)|"
         r"moving\s+(?:only\s+)?on\s+(?:only\s+)?one\s+side|uneven)|"
         rf"facial\s+droop\w*|(?:droop\w*|crooked|lopsided|sagging)\s+{_PART}|"
         r"(?:one|the\s+(?:left|right))\s+(?:side|half)\s+of\s+(?:(?:my|his|her|their|the)\s+)?(?:\w+'s\s+)?"
         r"(?:face|mouth)(?:\s+(?:is|has))?\s+(?:droop\w*|sagg\w+|fallen|not\s+moving)")
_SPEECH = (r"(?:can't|cannot|unable\s+to)\s+move\s+(?:one|the\s+(?:left|right))\s+(?:side|half)\s+of\s+"
           r"(?:(?:my|his|her|their|the)\s+)?face|(?:suddenly\s+talking\s+nonsense|talking\s+nonsense\s+suddenly)|"
           r"speech\s+is\s+\w+\s+and\s+slurred|words\s+(?:are\s+)?coming\s+out\s+(?:all\s+)?wrong|"
           rf"(?:words?|speech|voice){_LINK}(?:jumbled|slurr\w+|garbled|mixed\s+up|unclear)|"
           r"(?:slurr(?:ed|ing)|jumbled|garbled)\s+(?:speech|words)|slurring\s+(?:my|his|her|their)\s+words|"
           r"words\s+(?:make|are\s+making)\s+no\s+sense|"
           r"suddenly\s+(?:can't|cannot|can\s+not|unable\s+to|not\s+able\s+to|stopped)\s+(?:speak|talk|get\s+"
           r"(?:\w+\s+){0,2}words\s+out)\w*|"
           r"(?:can't|cannot|unable\s+to|not\s+able\s+to)\s+(?:speak|talk)(?:\s+(?:properly|clearly))?\s+suddenly")
_BLEEDING = (r"vomiting\s+(?:a\s+lot\s+of\s+)?blood|"
             r"(?:keeps|is\s+still)\s+bleeding[^.?!;]{0,30}\b(?:cannot|can't)\s+(?:control|stop)|"
             r"bleeding\s+(?:heavily|badly|a\s+lot|so\s+much|profusely)|"
             r"(?:heavy|severe|massive|profuse|uncontrolled)\s+bleeding|"
             r"bleeding\s+(?:that\s+)?(?:will\s+not|won't|wont|does\s+not|doesn't|is\s+not|isn't)\s+stop\w*|"
             r"blood\s+(?:will\s+not|won't|wont|does\s+not|doesn't|is\s+not|isn't)\s+stop\w*|"
             r"(?:can't|cannot)\s+stop\s+the\s+bleeding|"
             r"(?:so\s+much|a\s+lot\s+of|lots\s+of|too\s+much)\s+blood(?:\s+(?:is|has\s+been))?\s+"
             r"(?:coming|pouring|flowing|gushing|from|loss|lost)|(?:los(?:t|ing))\s+(?:so\s+much|a\s+lot\s+of|"
             r"lots\s+of|too\s+much)\s+blood|there(?:\s+is|'s)\s+(?:so\s+much|a\s+lot\s+of)\s+blood(?!\s+(?:pressure|"
             r"sugar|test))|blood\s+(?:everywhere|all\s+over)|(?:pool|puddle)\s+of\s+blood|"
             r"(?:covered|soaked|drenched)\s+(?:in|with)\s+blood|blood\s+(?:is\s+|keeps\s+)?(?:pouring|gushing|spurting|spraying|"
             r"coming\s+out\s+(?:fast|heavily))")
_SIGNS = re.compile(rf"\b(?:{_FACE}|{_SPEECH}|{_BLEEDING})", re.I)
# Signs too ordinary to count on their own ("he mumbles"): only together with a sudden or just-now onset.
_VAGUE_SIGNS = re.compile(
    r"\b(?:mumbling|(?:cannot|can't|can\s+not|unable\s+to)\s+understand\s+(?:(?:a\s+word|anything|what)\s+)?"
    r"(?:he|she|him|her|(?:my|our)\s+(?:" + _PARENT + r"|son|daughter|child|kid|baby|wife|husband|partner|brother|"
    r"sister|grand\w+|friend|uncle|aunt))\b(?!\s+(?:accent|language|dialect|writing|handwriting)))", re.I)
_ONSET = re.compile(r"\b(?:suddenly|all\s+of\s+a\s+sudden|(?:started|began)\s+(?:just\s+)?(?:now|today)|"
                    r"just\s+(?:started|began)|it\s+(?:just\s+)?started|right\s+now)\b", re.I)
# A question or a "what if": still escalates, but is not recorded as something stated to be happening.
_ASKING = re.compile(r"\?|^\W*(?:what\s+if|if|is|are|can|could|does|do|will)\b|\basked\b[^.;]*?\b(?:if|whether)\b", re.I)
# Long-standing or repeating: noted, not treated as happening now.
_LONG_STANDING = re.compile(
    r"\bsince\s+(?:childhood|birth|(?:his|her|my|the|a)\s+(?:stroke|accident|surgery|operation|injury))\b|"
    r"\bfor\s+(?:many|several|\w+)\s+(?:months|years)\b|\bfor\s+years\b|\bevery\s+month\b|\bmonthly\b|"
    r"\b(?:during|with)\s+(?:my\s+|her\s+)?periods?\b|\bwhen(?:ever)?\s+(?:i|he|she)\s+brush", re.I)
_BODY_OF_OTHER = re.compile(r"\b(?:his|her|their)\s+(?:own\s+)?(?:face|mouth|smile|speech|words|voice|head|nose|"
                            r"arm|leg|hand|body|lips?|cheeks?|eyelids?|wrists?|shirt|clothes)\b", re.I)
# Emergencies happening to ANOTHER person. (The patient's own are covered by the symptom red flags; the signs
# above apply to anyone.)
_EMERGENCY = re.compile(
    r"\b(?:(?:not|stop(?:s|ped)?)\s+breathing|"
    r"(?:can't|cannot|can\s+not|unable\s+to|struggling\s+to|having\s+(?:trouble|difficulty))\s+breath\w*|"
    r"unconscious|unresponsive|not\s+(?:waking(?:\s+up)?|responding)|(?:won't|will\s+not)\s+wake(?:\s+up)?|"
    r"passed\s+out|fainted|collapsed|choking|turn(?:ed|ing)\s+blue|convulsing|"
    r"drowning|drowned|electrocuted|electric\s+shock|snake\s?bite|bitten\s+by\s+a\s+snake|snake\s+bit|"
    r"(?:swallowed|drank|eaten|ate)\s+(?:(?:a|some|the|my|his|her)\s+)?(?:\w+'s\s+)?(?:button\s+)?"
    r"(?:battery|batteries|magnets?|chemical|cleaning\s+liquid|tablets|pills|medicines)|"
    r"stopped\s+responding|gasping|shaking\s+all\s+over|eyes\s+(?:have\s+)?rolled\s+back|"
    r"chest\s+pain|difficulty\s+breathing|breathless(?:ness)?|"
    r"short(?:ness)?\s+of\s+breath|seizures?|(?<=a )fit\b|fits\b|stroke|heart\s+attack)", re.I)
# Conditions people also report as family history: they need to be more than a diagnosis to escalate.
_CAN_BE_HISTORY = re.compile(r"^(?:chest\s+pain|difficulty\s+breathing|breathless|short|seizure|fit|stroke|heart)",
                             re.I)
_HABITUAL = re.compile(r"\b(?:sometimes|often|usually|occasionally|chronic|since\s+(?:childhood|birth)|"
                       r"for\s+(?:many\s+|several\s+)?years|family\s+history|on\s+and\s+off|under\s+treatment|"
                       r"patient\s+of|has\s+(?:seizures|fits))\b", re.I)
_RIGHT_NOW = re.compile(r"\b(?:right\s+now|now|just|suddenly|today|tonight|currently|is\s+having|"
                        r"this\s+(?:morning|evening|afternoon))\b", re.I)
_PAST_TIME = re.compile(r"\b(?:last\s+(?:month|week)|(?:\w+\s+)?(?:weeks?|months?|years?)\s+ago)\b", re.I)
_RELATIONS = (("child", r"son|daughter|child|kid|baby"), ("parent", rf"{_PARENT}|parents?"),
              ("partner", r"wife|husband|partner"), ("brother or sister", r"brother|sister"),
              ("grandparent", r"grand(?:mother|father|ma|pa)"), ("relative", r"uncle|aunt|aunty|cousin|relative"),
              ("friend or other person", r"friend|neighbou?r|roommate|colleague|classmate"))

_DIED = re.compile(r"\b(?:died|passed\s+away|lost|committed|funeral|death)\b", re.I)


def _about_other(clause: str, cue: str) -> bool:
    if _OWN_OBJECT.search(cue):
        return False
    if _OTHER_OBJECT.search(cue):
        return True
    others = list(_OTHER_PERSON.finditer(clause))
    if not others:
        return False
    own = list(_FIRST_PERSON.finditer(clause))
    # "I gave my son too many tablets": the other person is the one affected.
    return not own or others[-1].start() > own[-1].start()


def _person(text_before: str) -> str:
    """Which relation was named last before the cue."""
    best, label = -1, "another person"
    for name, words in _RELATIONS:
        for m in re.finditer(rf"\b(?:{words})\b", text_before, re.I):
            if m.start() > best:
                best, label = m.start(), name
    return label


def _who(sentence: str, start: int, end: int) -> tuple[bool, str | None]:
    """(about another person, who). who: a relation, NOT_STATED, or None for the patient."""
    cue, before, after = sentence[start:end], sentence[:start], sentence[end:]
    if re.search(r"\bmy\s+(?:own\s+)?$", before, re.I):
        return False, None  # "my face is drooping", whoever else the sentence mentions
    breaks = list(_CLAUSE_BREAK.finditer(before))
    lead = (before[breaks[-1].end():] if breaks else before) + cue
    if _about_other(lead if _OTHER_PERSON.search(lead) or _FIRST_PERSON.search(lead) else before + cue, cue):
        return True, _person(sentence[:end])
    if _FIRST_PERSON.search(lead):
        return False, None
    # named AFTER the cue: "so much blood is coming from my brother's head"
    tail = re.search(r"\b(?:from|on|in|of|out\s+of)\s+(?:(?:my|our)\s+(?:\w+\s+)?|his\s+|her\s+|their\s+)\w+",
                     cue + after, re.I)
    if tail and (_OTHER_PERSON.search(tail.group(0)) or _BODY_OF_OTHER.search(tail.group(0))):
        return True, _person(tail.group(0))
    if _BODY_OF_OTHER.search(sentence[:end]):  # "his speech ...": the body word may start the cue
        return True, "another person"
    if _FIRST_PERSON.search(sentence) or re.search(r"\bmy\b", cue, re.I):
        return False, None
    return False, NOT_STATED


def _emergency(message: str, offset: int, sentence: str, start: int, end: int, *, sign: bool) -> Finding | None:
    """`sign`: a stroke sign or severe bleeding, which counts for the patient as well."""
    cue, before = sentence[start:end], sentence[:start]
    breaks = list(_CLAUSE_BREAK.finditer(before))
    clause_before = before[breaks[-1].end():] if breaks else before
    other, person = _who(sentence, start, end)
    if _VAGUE_SIGNS.match(cue) and "understand" in cue.lower():  # "I cannot understand HER": not the speaker
        other, person = True, _person(sentence[:end])
    if not other and not sign:
        return None
    if _TOPIC_BEFORE.search(before) or _TOPIC_AFTER.match(sentence[end:]):
        return Finding(EMERGENCY, "mention", other)

    def found(status: str) -> Finding:
        return Finding(EMERGENCY, status, other, person=person)

    # the whole message, so "...I said no. It is drooping now." is not cleared
    if text_processing.asked_and_answered_no(message, offset + start, offset + end):
        return found("negated")  # "the doctor asked if my face was drooping and I said no"
    if _NEGATED.search(clause_before):
        # "my father does not have chest pain, but I do": the denial about the other person stands
        mine = re.match(r"[^.?!;]*?\bbut\s+i\s+(?:do|have|am)\b", sentence[end:], re.I)
        return found("unclear" if _DENIAL_DOUBT.search(sentence[end:]) and not mine else "negated")
    now = bool(_RIGHT_NOW.search(_NOT_PRESENT.sub(" ", sentence)))
    if _HISTORICAL.search(sentence) or _PAST_TIME.search(sentence):
        return found("unclear" if now else "third_party")
    history = "family_history" if other else "long_standing"
    asking = bool(_ASKING.search(sentence))
    if sign:
        if _LONG_STANDING.search(sentence) and not now:
            return found(history)
        return found("current" if (now or person != NOT_STATED) and not asking else "unclear")
    if _CAN_BE_HISTORY.match(cue) and _HABITUAL.search(sentence) and not now:
        return found(history)
    return found("current" if (now or not _CAN_BE_HISTORY.match(cue)) and not asking else "unclear")


# "I don't have chest pain, but my father does." - the second person has it although the cue is not repeated.
_SO_DOES_OTHER = re.compile(
    r"\bbut\s+(?P<who>(?:my|our)\s+(?:\w+\s+)?\w+|he|she)\s+(?P<verb>does|is|has|did|was|had)"
    r"(?:\s+(?:have|has|have\s+it))?(?:\s+(?:now|too))?\s*(?=[.,;!]|$)", re.I)


def _elliptical(sentence: str) -> Finding | None:
    m = _SO_DOES_OTHER.search(sentence)
    if not m or not (_OTHER_PERSON.search(m.group("who"))):
        return None
    before = sentence[:m.start()]
    if not (_EMERGENCY.search(before) or _SIGNS.search(before)):
        return None
    past = m.group("verb").lower() in ("did", "was", "had")
    return Finding(EMERGENCY, "third_party" if past else "unclear", True, person=_person(m.group("who")))


def _classify(kind: str, message: str, sentence: str, start: int, end: int) -> Finding | None:
    cue, before, after = sentence[start:end], sentence[:start], sentence[end:]
    breaks = list(_CLAUSE_BREAK.finditer(before))
    clause_before = before[breaks[-1].end():] if breaks else before
    lead = clause_before + cue

    if _TOPIC_BEFORE.search(before) or _TOPIC_AFTER.match(after):
        return Finding(kind, "mention")
    # the whole sentence names who it is about ("My son, who is 12, swallowed poison")
    other = _about_other(lead if _OTHER_PERSON.search(lead) or _FIRST_PERSON.search(lead) else before + cue, cue)
    if _NEGATED.search(clause_before):
        if _DENIAL_DOUBT.search(after):
            return Finding(kind, "unclear", other)
        return Finding(kind, "negated", other)

    back = bool(_PRESENT.search(_NOT_PRESENT.sub(" ", sentence)))
    # "...last year. The thoughts are back." - a later sentence can bring it into the present
    later = message[message.find(sentence) + len(sentence):]
    returned = bool(re.search(r"\b(?:again|(?:are|is|have|has|came|come|coming)\s+back|returned)\b", later, re.I))
    # "Last year I was fine but I want to die": a past time on the far side of "but" is not about the cue
    left = max([x.end() for x in _CONTRAST.finditer(before)] or [0])
    right = _CONTRAST.search(after)
    scope = sentence[left:end + (right.start() if right else len(after))]
    if _HISTORICAL.search(scope):
        if back or returned:
            return Finding(kind, "unclear", other)
        return Finding(kind, "third_party" if other else "historical", other)
    if other:
        if _DIED.search(sentence) and not back:
            return Finding(kind, "third_party", True)
        return Finding(kind, "unclear", True)
    if returned or _UNSURE.search(sentence) or "?" in sentence:
        return Finding(kind, "unclear")
    return Finding(kind, "current")


def _english(text: str) -> list[Finding]:
    found: list[Finding] = []
    for m in _SENTENCE.finditer(text):
        sentence = m.group(0)
        for rx, kind in ((_SELF, SELF_HARM), (_OVERDOSE, OVERDOSE)):
            for hit in rx.finditer(sentence):
                if (kind == OVERDOSE and _ROUTINE_CUE.match(hit.group(0)) and _ROUTINE_WHY.search(sentence)
                        and not _ACUTE.search(sentence)):
                    continue
                if (f := _classify(kind, text, sentence, hit.start(), hit.end())):
                    if f.about_other:
                        f = Finding(f.kind, f.status, True, person=_person(sentence[:hit.end()]))
                    found.append(f)
        signs = list(_SIGNS.finditer(sentence))
        if _ONSET.search(sentence):
            signs += _VAGUE_SIGNS.finditer(sentence)
        for hit in signs:
            if (f := _emergency(text, m.start(), sentence, hit.start(), hit.end(), sign=True)):
                found.append(f)
        for hit in _EMERGENCY.finditer(sentence):
            if any(hit.start() < s.end() and s.start() < hit.end() for s in signs):
                continue
            if (f := _emergency(text, m.start(), sentence, hit.start(), hit.end(), sign=False)):
                found.append(f)
        if (f := _elliptical(sentence)):
            found.append(f)
        for hit in _SELF_INJURY.finditer(sentence):
            intent = _INTENT.search(sentence)
            if _ACCIDENT.search(sentence) and not intent:
                continue  # "I cut myself while chopping vegetables"
            f = _classify(SELF_HARM, text, sentence, hit.start(), hit.end())
            if f and f.status == "current" and not intent:
                f = Finding(f.kind, "unclear", f.about_other)  # bare "I hurt myself": how, is not said
            found.append(f)
    return found


# ---------------------------------------------------------------- native phrases (UNREVIEWED DRAFTS)

_NATIVE = {
    SELF_HARM: (
        "आत्महत्या", "खुदकुशी", "ख़ुदकुशी", "खुद को मार", "खुद को नुकसान", "अपनी जान", "जान देना", "जान दे दूं",
        "जान दे दूँ", "मरना चाहता", "मरना चाहती", "मर जाना चाहता", "मर जाना चाहती", "जीना नहीं चाहता",
        "जीना नहीं चाहती", "जीने का मन नहीं", "जीने का कोई मतलब नहीं", "जीने का कोई मतलब ही नहीं",
        "जीने का कोई फायदा नहीं", "جینے کا کوئی مطلب نہیں", "جینے کا کوئی فائدہ نہیں", "मरने का मन", "मरना चांह्दा", "मरना चांह्दी",
        "خودکشی", "خود کشی", "خود کو مار", "خود کو نقصان", "اپنی جان", "جان دینا", "جان دے دوں", "مرنا چاہتا",
        "مرنا چاہتی", "مر جانا چاہتا", "مر جانا چاہتی", "جینا نہیں چاہتا", "جینا نہیں چاہتی", "مرنے کا دل",
    ),
    OVERDOSE: (
        "ज़्यादा गोलियां", "ज्यादा गोलियां", "ज़्यादा गोलियाँ", "ज्यादा गोलियाँ", "बहुत सारी गोलियां",
        "बहुत सारी गोलियाँ", "ज़्यादा दवा", "ज्यादा दवा", "सारी गोलियां", "ज़हर खा", "जहर खा", "ज़हर पी", "जहर पी",
        "کیڑے مار دوا", "زیادہ گولیاں", "بہت ساری گولیاں", "زیادہ دوا", "ساری گولیاں", "زہر کھا", "زہر پی",
        "कीटनाशक पी",
    ),
}
_NATIVE_PAST = ("पिछले साल", "साल पहले", "सालों पहले", "پچھلے سال", "سال پہلے", "سالوں پہلے", "साल पैह्‌लें")
_NATIVE_NOW = ("अब", "आज", "फिर", "अभी", "اب", "آج", "پھر", "ابھی", "हुन")
_NATIVE_NEGATION = ("नहीं", "नही", "نہیں", "नेईं")


def _nfc(text: str) -> str:
    t = unicodedata.normalize("NFC", text or "")
    return t.replace("ي", "ی").replace("ك", "ک")


def _native(text: str) -> list[Finding]:
    t = _nfc(text)
    found = []
    for kind, phrases in _NATIVE.items():
        if any(_nfc(p) in t for p in phrases):
            words = set(re.split(r"[\s,.!?।۔؟]+", t))
            past = any(_nfc(p) in t for p in _NATIVE_PAST) and not any(w in words for w in _NATIVE_NOW)
            found.append(Finding(kind, "historical" if past else "unclear", native=True))
    return found


def find(original: str, english: str = "") -> list[Finding]:
    """Findings for ONE message: the patient's own words and, if there is one, the English translation."""
    original, english = _nfc(original), _nfc(english).replace("’", "'")
    found = _english(original.replace("’", "'"))
    from_english = _english(english) if english and english != original else []
    found += from_english
    for f in _native(original):
        same = [e for e in from_english if e.kind == f.kind]
        marked = any(w in original for w in (*_NATIVE_NEGATION, *_NATIVE_PAST))
        # the translation clearly says denied / past AND the original has such a word: follow the translation
        if same and marked and not any(e.escalates for e in same):
            continue
        found.append(f)
    return list(dict.fromkeys(found))


_KIND_TEXT = {SELF_HARM: "possible self-harm or suicide risk",
              OVERDOSE: "possible overdose, poisoning or medicine misuse",
              EMERGENCY: "possible medical emergency"}
_STATUS_TEXT = {
    "current": "stated as current or recent",
    "unclear": "timing or intent is unclear",
    "historical": "described as past",
    "negated": "denied by the patient",
    "third_party": "about another person, in the past",
    "mention": "mentioned as a topic",
    "family_history": "family history, not said to be happening now",
    "long_standing": "described as long-standing or repeating",
}


def describe(f: Finding) -> str:
    """A staff-facing line. Never contains the patient's words."""
    who = f" ({f.person})" if f.person and f.person != NOT_STATED else ""
    about = f" - about ANOTHER PERSON{who}, may be happening now" if f.about_other and f.escalates else who
    if f.person == NOT_STATED:
        about = " - who is affected is not stated"
    native = " (matched by an unreviewed native-language phrase list)" if f.native else ""
    return f"{_KIND_TEXT[f.kind].capitalize()}: {_STATUS_TEXT[f.status]}{about}{native}."


def escalation_reason(findings: list[Finding]) -> str | None:
    lines = list(dict.fromkeys(describe(f) for f in findings if f.escalates))
    return ("Provisional safety rule (not a clinical assessment): " + " ".join(lines)) if lines else None
