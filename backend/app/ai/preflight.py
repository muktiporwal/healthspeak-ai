"""Check, before a demonstration, which speech model and device will really be used.

Run from backend/:
    ..\\.venv\\Scripts\\python.exe -m app.ai.preflight          # settings, GPU, files
    ..\\.venv\\Scripts\\python.exe -m app.ai.preflight --load   # also load the model and confirm

Exit code 0 = ready, 1 = problem. Uses no database and prints no patient data or secrets.
"""

import argparse
import sys

from app.ai.model_loader import EngineUnavailable, asr_slot, resolve_device, startup_report
from app.core.config import get_settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--load", action="store_true", help="load the speech model and report what was loaded")
    parser.add_argument("--require-gpu", action="store_true", help="fail unless the model will run on an NVIDIA GPU")
    args = parser.parse_args(argv)

    settings = get_settings()
    info, warnings = startup_report()
    for line in info:
        print(line)
    for line in warnings:
        print(f"WARNING: {line}")
    if not settings.ai_enabled:
        return 1
    if args.require_gpu and resolve_device(settings.ai_device) != "cuda":
        print("PROBLEM: no NVIDIA GPU would be used. Nothing was switched.")
        return 1
    if not args.load:
        return 1 if any("missing" in w or "fail" in w or "not installed" in w for w in warnings) else 0

    try:
        engine = asr_slot.get()
    except EngineUnavailable as exc:
        print(f"PROBLEM: {exc}")
        return 1
    model = engine._pipe.model
    millions = sum(p.numel() for p in model.parameters()) / 1e6
    print(f"LOADED: {engine.model_id} on {engine.device}, {millions:.0f}M parameters, "
          f"{asr_slot.status().load_seconds} s")
    if engine.device == "cuda":
        import torch

        free, total = torch.cuda.mem_get_info()
        print(f"GPU memory free after loading: {free / 2**30:.1f} of {total / 2**30:.1f} GB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
