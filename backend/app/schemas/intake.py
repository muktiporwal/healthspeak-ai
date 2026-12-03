"""Conversation, message and intake shapes."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator

from app.ai import guardrails
from app.core.enums import (
    ContentLanguage,
    ConversationStatus,
    Gender,
    InputMode,
    IntakePriority,
    MessageSender,
    PrioritySource,
    ReviewStatus,
    TranscriptionStatus,
    TranslationStatus,
)

from app.schemas.history import SymptomOut  # noqa: E402

MAX_MESSAGE_CHARS = 4000
MAX_FINAL_TEXT_CHARS = 20000


def _not_blank(v: str) -> str:
    if not v or not v.strip():
        raise ValueError("Text cannot be empty.")
    return v


class MessageCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Stored exactly as sent (only checked for being non-empty).
    content: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    input_mode: InputMode = InputMode.TEXT
    language: ContentLanguage = ContentLanguage.EN
    # Required for input_mode "voice_server": the transcription the patient reviewed.
    transcription_id: uuid.UUID | None = None

    @field_validator("content")
    @classmethod
    def check_content(cls, v: str) -> str:
        if guardrails.has_invalid_characters(v):
            raise ValueError("Text contains characters that are not allowed.")
        if not guardrails.has_visible_text(v):
            raise ValueError("Text cannot be empty.")
        return _not_blank(v)

    @model_validator(mode="after")
    def check_transcription(self):
        if (self.input_mode == InputMode.VOICE_SERVER) != (self.transcription_id is not None):
            raise ValueError("transcription_id is required for voice_server messages and only for them.")
        return self


class TranscriptionOut(BaseModel):
    """Machine transcript for the patient to review before sending."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: TranscriptionStatus
    language: ContentLanguage
    text: str | None = Field(validation_alias="transcript_text")
    duration_seconds: float | None
    model_id: str | None
    model_revision: str | None = None
    device: str | None = None
    processing_ms: int | None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def limitation(self) -> str | None:
        """Honest warning shown beside the transcript when the speech model does not really
        support the spoken language (currently Dogri)."""
        from app.ai.speech_to_text import ASR_LIMITATION

        return ASR_LIMITATION.get(ContentLanguage(self.language))

    @computed_field  # type: ignore[prop-decorator]
    @property
    def suggested_text(self) -> str | None:
        """Dogri only: the raw transcript with a few Hindi function words respelled the Dogri way.

        A display aid, NOT speech recognition. `text` (the raw transcript) is unchanged and stays the
        stored record; this value is never saved by itself: only what the patient approves is.
        """
        if self.language != ContentLanguage.DOI or not self.text:
            return None
        from app.ai.dogri_normalize import suggest

        s = suggest(self.text)
        return s.text if s.changed else None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def suggestion_changes(self) -> list[dict]:
        if self.language != ContentLanguage.DOI or not self.text:
            return []
        from app.ai.dogri_normalize import suggest

        return suggest(self.text).changes


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    seq: int
    sender: MessageSender
    input_mode: InputMode
    language: ContentLanguage
    content: str
    # Machine translation of a Hindi/Urdu patient message (the original `content` is unchanged).
    english_text: str | None = None
    # Assistant messages: stage, question asked, symptoms understood, urgency, preliminary
    # department. Patient messages: details found in their reply.
    meta: dict | None = None
    created_at: datetime


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: ConversationStatus
    created_at: datetime
    submitted_at: datetime | None
    messages: list[MessageOut]


class MessageExchange(BaseModel):
    """The patient's stored message plus the assistant's acknowledgement."""

    patient_message: MessageOut
    assistant_message: MessageOut


class IntakePatientSummary(BaseModel):
    id: uuid.UUID
    full_name: str
    age: int
    gender: Gender
    preferred_language: ContentLanguage


class IntakeRevisionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    field: str
    old_value: str | None
    new_value: str | None
    reason: str | None
    edited_by_user_id: uuid.UUID | None
    created_at: datetime


class IntakeListItem(BaseModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    patient_name: str
    original_language: ContentLanguage
    snippet: str
    translation_status: TranslationStatus
    review_status: ReviewStatus
    created_at: datetime
    suggested_department: str | None = None
    needs_attention: bool = False
    priority: IntakePriority = IntakePriority.NORMAL
    priority_source: PrioritySource = PrioritySource.SYSTEM
    analysis_status: str = "completed"  # completed | failed | waiting_for_translation
    safety_review: bool = False  # there is a safety reason or warning to read


class SafetyOut(BaseModel):
    """Staff-only safety record, worked out from the stored messages (see services/safety_service.py)."""

    analysis_status: str
    reasons: list[str] = []  # why this should be treated as urgent
    warnings: list[str] = []
    statements: list[dict] = []  # the patient's own words behind them: seq, language, text, english, why


class AnalysisOut(BaseModel):
    """Rule-based, UNCONFIRMED machine output. Every item quotes the source words."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source: str
    summary: str
    extraction: dict
    suggestion: dict
    suggested_department_id: uuid.UUID | None
    needs_attention: bool
    engine_version: str
    ruleset_version: str
    created_at: datetime


class DepartmentRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str


class IntakeList(BaseModel):
    items: list[IntakeListItem]
    total: int


class IntakeStaffView(BaseModel):
    """Everything staff need to review an intake. Unreviewed text is labelled by review_status."""

    id: uuid.UUID
    patient: IntakePatientSummary
    original_language: ContentLanguage
    original_text: str
    english_text: str | None
    translation_status: TranslationStatus
    translation_model: str | None
    translation_error: str | None
    final_text: str | None
    review_status: ReviewStatus
    reviewed_by_user_id: uuid.UUID | None
    reviewed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    messages: list[MessageOut]
    revisions: list[IntakeRevisionOut]
    analysis: AnalysisOut | None
    confirmed_department: DepartmentRef | None
    # Symptoms of the latest analysis with staff decisions (empty for analyses made before they existed).
    symptoms: list[SymptomOut] = []
    # Urgent / Normal flag: set by the emergency rules (never lowered by them), changeable by staff with a reason.
    priority: IntakePriority = IntakePriority.NORMAL
    priority_source: PrioritySource = PrioritySource.SYSTEM
    priority_reason: str | None = None
    priority_changed_at: datetime | None = None
    priority_changed_by_user_id: uuid.UUID | None = None
    # Per-field evidence (exact / possible / staff / not found), see app/services/evidence.py
    field_evidence: list[dict] = []
    safety: SafetyOut | None = None


class IntakePatientView(BaseModel):
    """What a patient sees about their own submission."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    original_language: ContentLanguage
    original_text: str
    review_status: ReviewStatus
    created_at: datetime
    reviewed_at: datetime | None
    # Only the department STAFF confirmed is shown to patients, never the AI suggestion.
    confirmed_department_name: str | None = None


class IntakeCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    final_text: str = Field(min_length=1, max_length=MAX_FINAL_TEXT_CHARS)
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("final_text")
    @classmethod
    def check_text(cls, v: str) -> str:
        return _not_blank(v)


class PriorityChange(BaseModel):
    """A staff member sets the Urgent / Normal flag. The reason is required and kept."""

    model_config = ConfigDict(extra="forbid")

    priority: IntakePriority
    reason: str = Field(min_length=3, max_length=500)

    @field_validator("reason")
    @classmethod
    def reason_not_blank(cls, v: str) -> str:
        if len(v.strip()) < 3:
            raise ValueError("Please give a short reason.")
        return v.strip()


class IntakeConfirm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Staff choose the department (the AI suggestion is only advice).
    department_id: uuid.UUID
    # Optional last edit made at the moment of confirming.
    final_text: str | None = Field(default=None, max_length=MAX_FINAL_TEXT_CHARS)
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("final_text")
    @classmethod
    def check_text(cls, v: str | None) -> str | None:
        return _not_blank(v) if v is not None else None
