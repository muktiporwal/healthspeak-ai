"""Whisper Medium is the default, a missing GPU is reported, and the app never changes model by itself."""

import pytest

from app.ai import model_loader
from app.ai.model_loader import EngineUnavailable, ModelSlot
from app.core.config import Settings

MEDIUM = ("openai/whisper-medium", "abdf7c39ab9d0397620ccaea8974cc764cd0953e")


def _defaults(**kw):
    return Settings(_env_file=None, **kw)


def test_default_speech_model_is_pinned_medium(monkeypatch):
    for name in ("ASR_MODEL_ID", "ASR_MODEL_REVISION"):
        monkeypatch.delenv(name, raising=False)
    s = _defaults()
    assert (s.asr_model_id, s.asr_model_revision) == MEDIUM


def test_cuda_requested_without_a_gpu_is_a_clear_error(monkeypatch):
    torch = pytest.importorskip("torch")
    pytest.importorskip("transformers")
    from app.ai.speech_to_text import WhisperEngine

    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    with pytest.raises(EngineUnavailable, match="cannot use an NVIDIA GPU"):
        WhisperEngine(_defaults(ai_device="cuda", ai_enabled=True))


def test_report_warns_about_medium_on_cpu_and_missing_files_without_switching(monkeypatch):
    monkeypatch.setattr(model_loader, "_settings", lambda: _defaults(ai_device="cpu", ai_enabled=True))
    monkeypatch.setattr(model_loader, "gpu_info", lambda: {
        "torch": "x", "cuda_available": False, "gpu_name": None, "gpu_memory_gb": None})
    monkeypatch.setattr(model_loader, "model_files_present", lambda *a: False)
    info, warnings = model_loader.startup_report()
    assert MEDIUM[0] in info[0] and MEDIUM[1] in info[0]
    assert any("NOT switched" in w for w in warnings)
    assert any("missing" in w for w in warnings)


def test_status_reports_what_is_loaded_not_what_is_configured():
    class Engine:
        model_id, revision, device = "loaded/model", "abc", "cuda"

    slot = ModelSlot("Speech recognition", lambda: "configured/model", Engine, lambda: "def")
    assert (slot.status().model_id, slot.status().revision) == ("configured/model", "def")
    slot.get()
    status = slot.status()
    assert (status.model_id, status.revision, status.device) == ("loaded/model", "abc", "cuda")
