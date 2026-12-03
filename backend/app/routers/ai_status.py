"""Status of the local AI models (D8 Kiosk and Voice AI Status, model part)."""

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.ai import audio
from app.ai.model_loader import EngineUnavailable, asr_slot, gpu_info, translation_slot
from app.core.config import get_settings
from app.core.enums import Role
from app.core.permissions import require_roles
from app.ml import model as ml_model

router = APIRouter(prefix="/ai", tags=["ai"])


class ModelStatusOut(BaseModel):
    name: str
    model_id: str
    state: str
    device: str | None
    detail: str | None
    loaded_at: datetime | None
    load_seconds: float | None
    revision: str | None = None


class GpuOut(BaseModel):
    torch: str | None
    cuda_available: bool
    gpu_name: str | None
    gpu_memory_gb: float | None


TRIAGE_USE = {
    "department": "Experimental suggestion; staff confirm the department. Emergency rules are unaffected.",
    "priority": "Experimental, shadow only: does not determine priority. Emergency rules override it.",
}


class TriageModelOut(BaseModel):
    name: str
    state: str
    detail: str | None
    threshold: float | None
    info: dict | None
    experimental: bool = True
    use: str


class AiStatusOut(BaseModel):
    ai_enabled: bool
    ffmpeg_available: bool
    audio_retention: bool
    ai_device: str  # the configured setting: auto | cpu | cuda
    gpu: GpuOut
    models: list[ModelStatusOut]
    triage_models: list[TriageModelOut]


@router.get("/status", response_model=AiStatusOut,
            dependencies=[Depends(require_roles(Role.STAFF, Role.ADMIN))])
def ai_status(load: bool = False) -> AiStatusOut:
    """Model states. `?load=true` tries to load any model not yet loaded (may take seconds)."""
    if load:
        for slot in (asr_slot, translation_slot):
            try:
                slot.get()
            except EngineUnavailable:
                pass
    s = get_settings()
    triage = [ml_model.get(name) for name in ml_model.NAMES]
    return AiStatusOut(
        ai_enabled=s.ai_enabled, ffmpeg_available=audio.ffmpeg_available(s),
        audio_retention=s.audio_keep_after_processing,
        ai_device=s.ai_device, gpu=GpuOut(**gpu_info()),
        models=[ModelStatusOut(**vars(slot.status())) for slot in (asr_slot, translation_slot)],
        triage_models=[TriageModelOut(name=m.name, state=m.state, detail=m.detail,
                                      threshold=m.threshold if m.state == "ready" else None, info=m.info,
                                      use=TRIAGE_USE[m.name])
                       for m in triage],
    )
