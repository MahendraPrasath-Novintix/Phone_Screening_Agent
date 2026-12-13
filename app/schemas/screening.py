from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class JobContext(BaseModel):
    title: str | None = None
    description: str | None = None
    required_skills: list[str] = Field(default_factory=list)
    location: str | None = None
    ctc_min_lpa: float | None = Field(default=None, ge=0)
    ctc_max_lpa: float | None = Field(default=None, ge=0)


class CandidateInput(BaseModel):
    candidate_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=200)
    phone_number: str = Field(pattern=r"^\+[1-9]\d{7,14}$")
    resume_text: str | None = Field(default=None, max_length=50_000)
    resume_url: HttpUrl | None = None


class ScreeningCreate(BaseModel):
    candidate: CandidateInput
    job_id: str = Field(min_length=1, max_length=128)
    job: JobContext = Field(default_factory=JobContext)
    screening_questions: list[str] = Field(default_factory=list)


class ScreeningCreated(BaseModel):
    screening_id: str
    status: str
    created_at: datetime


class ResumeScreeningCreated(BaseModel):
    screening_id: str
    status: str
    candidate_id: str
    candidate_name: str
    phone_number: str
    extracted_phone_candidates: list[str]
    job_id: str


class CallResult(BaseModel):
    screening_id: str
    call_sid: str
    call_status: str


class ScreeningRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    screening_id: str
    candidate_id: str
    candidate_name: str
    candidate_phone: str
    job_id: str
    job: JobContext
    status: str
    call_sid: str | None = None
    call_status: str | None = None
    duration_seconds: int | None = None
    transcript: str
    has_resume_context: bool = False
    created_at: datetime
    updated_at: datetime


class TranscriptEvaluationRequest(BaseModel):
    transcript: str = Field(min_length=1, max_length=100_000)

