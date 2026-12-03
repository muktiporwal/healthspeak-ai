"""What the models read. Training and inference use this SAME function.

Input = the patient's description with the parts that are not about their current symptoms removed, plus one
token per symptom the existing extractor reports:

- a clause whose only symptoms are denied, past or about another person is dropped;
- a clause that is clearly past or about another person is dropped even without a vocabulary symptom;
- unclear mentions are KEPT (same principle as the safety rules).
"""

import re

from app.ai import text_processing

FEATURE_VERSION = "features-1"
_CLAUSE = re.compile(r"[^.!?;\n,]+(?:[.!?;\n,]+|$)")
_BUT = re.compile(r"\s+(?=but\b)", re.IGNORECASE)
_WORD = re.compile(r"[A-Za-z']+")


def _clauses(text: str) -> list[tuple[int, int]]:
    spans = []
    for m in _CLAUSE.finditer(text):
        start = m.start()
        for cut in _BUT.finditer(m.group(0)):
            spans.append((start, m.start() + cut.start()))
            start = m.start() + cut.end()
        spans.append((start, m.end()))
    return spans


def model_input(source_text: str) -> str:
    """"" if nothing describes the patient's own current complaint."""
    text = text_processing.normalize(source_text)
    extraction = text_processing.extract(text)
    reported = {id(m) for m in extraction.reported}
    kept, terms = [], []
    for start, end in _clauses(text):
        inside = [m for m in extraction.mentions if start <= m.evidence.start < end]
        mine = [m for m in inside if id(m) in reported]
        if inside and not mine:
            continue
        words = list(_WORD.finditer(text, start, end))
        if not words:
            continue
        if not mine:
            status = text_processing.classify_context(text, words[-1].start(), words[-1].end()).status
            if status in ("historical", "third_party"):
                continue
        kept.append(text[start:end].strip(" .,;!?\n"))
        terms += [m.term for m in mine]
    if not kept:
        return ""
    tokens = ["symptom_" + re.sub(r"\W+", "_", t).strip("_") for t in dict.fromkeys(terms)]
    return " . ".join(kept) + (" " + " ".join(tokens) if tokens else "")
