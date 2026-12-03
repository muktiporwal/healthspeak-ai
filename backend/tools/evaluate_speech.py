"""Compare local Whisper models on a folder of recordings, using the application's own engine and extractor.

Run from backend/:
    ..\\.venv\\Scripts\\python.exe tools\\evaluate_speech.py <audio folder> --out results.json

The folder holds the audio files and manifest.csv with the columns
    file, language (en|hi|ur), group, speed, voice, reference, medicines, source (synthetic|recorded)

Reports word and character error rate, symptom retention, negation, numbers, medicine names, time and
GPU memory. Nothing is downloaded, no database is used. Use made-up sentences only, never patient audio.
Results on synthetic voices say nothing about real patients.
"""

import argparse
import csv
import json
import re
import statistics
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ai import audio  # noqa: E402
from app.ai.speech_to_text import WhisperEngine  # noqa: E402
from app.ai.text_processing import extract  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.enums import ContentLanguage  # noqa: E402

MODELS = {
    "small": ("openai/whisper-small", "973afd24965f72e36ca33b3055d56a652f456b4d"),
    "medium": ("openai/whisper-medium", "abdf7c39ab9d0397620ccaea8974cc764cd0953e"),
}
UNITS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen " \
        "sixteen seventeen eighteen nineteen".split()
TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
SPELLING = {"diarrhea": "diarrhoea", "mg": "milligrams"}
NEGATIONS = {"no", "not", "never", "cannot", "dont", "didnt", "नहीं", "ना", "نہیں", "نہ"}
NOT_THE_PATIENTS = {  # sentence -> symptom words that are denied in it
    "I do not have chest pain.": {"chest pain"},
    "I have no fever, but I have a bad cough.": {"fever"},
    "There is no vomiting and no diarrhoea.": {"vomiting", "diarrhoea"},
    "I never had breathing difficulty before today.": set(),
}


def _numbers_to_digits(words: list[str]) -> list[str]:
    """'five hundred' -> '500', so that a correct transcript written with digits is not counted wrong."""
    out, value, active = [], 0, False
    for w in words:
        if w in UNITS or w in TENS:
            value, active = value + (UNITS.index(w) if w in UNITS else TENS[w]), True
        elif w == "hundred" and active:
            value *= 100
        else:
            if active:
                out.append(str(value))
                value, active = 0, False
            out.append(w)
    return out + ([str(value)] if active else [])


def words(text: str) -> list[str]:
    text = unicodedata.normalize("NFC", text).lower().replace("’", "'").replace("don't", "do not").replace("'", "")
    text = re.sub(r"(\d)(mg)\b", r"\1 \2", text)  # "500mg" is the same as "500 milligrams"
    kept = "".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in text)
    return _numbers_to_digits([SPELLING.get(w, w) for w in kept.split()])


def distance(a, b) -> int:
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (x != y))
    return row[-1]


def add_noise(x, snr_db: int, seed: int):
    noise = np.random.default_rng(seed).standard_normal(len(x)).astype(np.float32)
    noise *= np.sqrt(np.mean(x ** 2) / (10 ** (snr_db / 10)) / np.mean(noise ** 2))
    return np.clip(x + noise, -1, 1).astype(np.float32)


CONDITIONS = {
    "clean": lambda x, seed: x,
    "noise10dB": lambda x, seed: add_noise(x, 10, seed),
    "noise0dB": lambda x, seed: add_noise(x, 0, seed),
    "quiet": lambda x, seed: x * (0.02 / max(float(np.max(np.abs(x))), 1e-6)),
    "padded3s": lambda x, seed: add_noise(
        np.concatenate([np.zeros(48000, np.float32), x, np.zeros(48000, np.float32)]), 30, seed),
}


def load_engine(name: str, device: str) -> WhisperEngine:
    model_id, revision = MODELS[name]
    return WhisperEngine(get_settings().model_copy(update={
        "asr_model_id": model_id, "asr_model_revision": revision, "ai_device": device,
        "ai_allow_download": False}))


def score(row: dict, hyp: str) -> dict:
    ref_w, hyp_w = words(row["reference"]), words(hyp)
    ref_c, hyp_c = " ".join(ref_w), " ".join(hyp_w)
    out = {"word_errors": distance(ref_w, hyp_w), "words": len(ref_w),
           "char_errors": distance(ref_c, hyp_c), "chars": len(ref_c)}
    digits = [w for w in ref_w if w.isdigit()]
    out["numbers"], out["numbers_kept"] = len(digits), sum(d in hyp_w for d in digits)
    medicines = [m for m in (row.get("medicines") or "").lower().split(";") if m]
    out["medicines"], out["medicines_kept"] = len(medicines), sum(m in hyp_w for m in medicines)
    negated = bool(NEGATIONS & set(ref_w))
    out["negations"], out["negations_kept"] = int(negated), int(negated and bool(NEGATIONS & set(hyp_w)))
    if row["language"] == "en":
        want = {m.term for m in extract(row["reference"]).reported}
        got = {m.term for m in extract(hyp).reported}
        out["symptoms"], out["symptoms_kept"] = len(want), len(want & got)
        out["denied_reported"] = sorted(NOT_THE_PATIENTS.get(row["reference"], set()) & got)
    return out


def summarise(rows: list[dict]) -> dict:
    total = lambda key: sum(r.get(key, 0) for r in rows)  # noqa: E731
    seconds = sorted(r["seconds"] for r in rows)
    return {
        "clips": len(rows),
        "wer_percent": round(100 * total("word_errors") / max(total("words"), 1), 2),
        "cer_percent": round(100 * total("char_errors") / max(total("chars"), 1), 2),
        "symptoms": f"{total('symptoms_kept')}/{total('symptoms')}",
        "negation_words": f"{total('negations_kept')}/{total('negations')}",
        "denied_reported_as_present": sum(len(r.get("denied_reported", [])) for r in rows),
        "numbers": f"{total('numbers_kept')}/{total('numbers')}",
        "medicine_names": f"{total('medicines_kept')}/{total('medicines')}",
        "median_seconds": round(statistics.median(seconds), 2),
        "max_seconds": round(seconds[-1], 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--models", default="small,medium")
    parser.add_argument("--device", default="cuda", choices=["cuda", "cpu"])
    parser.add_argument("--conditions", default=",".join(CONDITIONS))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    settings = get_settings()
    with open(args.folder / "manifest.csv", encoding="utf-8-sig", newline="") as handle:
        manifest = list(csv.DictReader(handle))
    clips = []
    for row in manifest:
        samples, _ = (audio.decode(args.folder / row["file"], settings) if row["group"] != "short"
                      else (_decode_short(args.folder / row["file"], settings), 0))
        clips.append((row, np.array(samples, dtype=np.float32)))

    report = {"device": args.device, "sources": sorted({r["source"] for r in manifest}), "models": {}}
    for name in args.models.split(","):
        if args.device == "cuda":
            import torch

            torch.cuda.empty_cache()
            torch.cuda.reset_peak_memory_stats()
        engine = load_engine(name, args.device)
        engine.transcribe(clips[0][1], ContentLanguage(clips[0][0]["language"]))  # warm-up
        rows = []
        for condition in args.conditions.split(","):
            for index, (row, samples) in enumerate(clips):
                changed = CONDITIONS[condition](samples, 1000 + index)  # same noise for every model
                result = engine.transcribe(changed, ContentLanguage(row["language"]))
                rows.append({**{k: row[k] for k in ("file", "language", "group", "speed", "source")},
                             "condition": condition, "hypothesis": result.text,
                             "reference": row["reference"], "seconds": result.processing_ms / 1000,
                             **score(row, result.text)})
        block = {"model_id": engine.model_id, "revision": engine.revision, "overall": summarise(rows)}
        for key in ("language", "condition", "group", "speed"):
            groups = defaultdict(list)
            for r in rows:
                groups[r[key]].append(r)
            block[f"by_{key}"] = {k: summarise(v) for k, v in groups.items()}
        silence = np.zeros(16000 * 5, np.float32)
        noise = add_noise((0.05 * np.sin(np.arange(80000) / 3)).astype(np.float32), -10, 7)
        block["no_speech_output"] = {
            "silence": engine.transcribe(silence, ContentLanguage.EN).text[:80],
            "noise_only": engine.transcribe(noise, ContentLanguage.EN).text[:80]}
        english = [(r, x) for r, x in clips if r["language"] == "en" and r["group"] == "symptom"][:9]
        if english:
            joined = np.concatenate([x for _, x in english])
            result = engine.transcribe(joined, ContentLanguage.EN)
            ref = words(" ".join(r["reference"] for r, _ in english))
            block["long_recording"] = {
                "audio_seconds": round(len(joined) / 16000, 1), "seconds": result.processing_ms / 1000,
                "wer_percent": round(100 * distance(ref, words(result.text)) / len(ref), 2)}
        if args.device == "cuda":
            block["gpu_peak_reserved_gb"] = round(torch.cuda.max_memory_reserved() / 2**30, 2)
        block["rows"] = rows
        report["models"][name] = block
        del engine
        print(f"\n=== {name} ({args.device}) {block['overall']}")
        for key in ("condition", "group", "speed", "language"):
            for k, v in block[f"by_{key}"].items():
                print(f"  {key:9} {k:10} WER {v['wer_percent']:6.2f}  CER {v['cer_percent']:6.2f}  symptoms "
                      f"{v['symptoms']:8} numbers {v['numbers']:8} medicines {v['medicine_names']:7} "
                      f"negation {v['negation_words']}")
        for k in ("long_recording", "no_speech_output", "gpu_peak_reserved_gb"):
            print(f"  {k}: {block.get(k)}")
    if args.out:
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\nsaved {args.out}")
    return 0


def _decode_short(path: Path, settings):
    """One-word answers can be shorter than the upload minimum; read them without that check."""
    import subprocess

    raw = subprocess.run([settings.ffmpeg_path, "-nostdin", "-loglevel", "error", "-i", str(path),
                          "-f", "f32le", "-ac", "1", "-ar", "16000", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


if __name__ == "__main__":
    sys.exit(main())
