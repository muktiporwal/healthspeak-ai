"""Doctor verification shapes. There is deliberately NO role field anywhere here."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.core.enums import DoctorVerification
from app.schemas.user import UserOut


class DoctorProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    qualification: str
    specialization: str
    registration_number: str
    registration_authority: str
    hospital_name: str
    years_experience: int
    verification_status: DoctorVerification
    reviewed_at: datetime | None
    review_note: str | None
    created_at: datetime


class DoctorApplicationOut(BaseModel):
    """What an administrator reviews. Only profile fields, never the password hash."""

    user: UserOut
    profile: DoctorProfileOut


class DoctorApplicationList(BaseModel):
    items: list[DoctorApplicationOut]
    total: int


class DoctorDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Required when rejecting (shown to the doctor); optional note when approving.
    note: str | None = Field(default=None, max_length=500)


class DoctorStatusOut(BaseModel):
    """The signed-in doctor's own verification state."""

    status: DoctorVerification
    profile: DoctorProfileOut | None
    user_id: uuid.UUID
