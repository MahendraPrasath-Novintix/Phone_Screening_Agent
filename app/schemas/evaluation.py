from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CandidateDetails(BaseModel):
    current_company: str | None = None
    role_responsibilities: str | None = None
    relevant_experience: str | None = None
    project_highlight: str | None = None
    native_location: str | None = None
    preferred_location: str | None = None
    notice_period_days: int | None = Field(default=None, ge=0)
    current_ctc_lpa: float | None = Field(default=None, ge=0)
    expected_ctc_lpa: float | None = Field(default=None, ge=0)
    notice_period_remarks: str | None = None
    ctc_remarks: str | None = None
    candidate_interest: Literal["interested", "not_interested", "undecided", "unknown"] = "unknown"
    evidence: dict[str, str] = Field(default_factory=dict, description="Transcript excerpts supporting non-null field values")


class CommunicationEvaluation(BaseModel):
    rating: Literal["clear", "adequate", "unclear", "not_assessed"] = "not_assessed"
    strengths: list[str] = Field(default_factory=list)
    evidence: str | None = None


class TechnicalResponse(BaseModel):
    question: str
    answer_summary: str | None = None
    evidence: str | None = None


class ScreeningEvaluation(BaseModel):
    communication: CommunicationEvaluation = Field(default_factory=CommunicationEvaluation)
    technical_responses: list[TechnicalResponse] = Field(default_factory=list)
    candidate_interest: str = "Unknown"
    availability: str = "Unknown"
    location_alignment: str = "Not assessed"
    compensation_alignment: str = "Not assessed"
    concerns: list[str] = Field(default_factory=list)


class RecruiterFeedback(BaseModel):
    summary: str
    strengths: list[str] = Field(default_factory=list)
    concerns: list[str] = Field(default_factory=list)
    recommended_next_step: str


class CallMetadata(BaseModel):
    call_status: str
    duration_seconds: int | None = Field(default=None, ge=0)
    transcript_available: bool


class ScreeningReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate_name: str
    candidate_id: str
    job_id: str
    screening_status: Literal["completed", "incomplete", "declined", "interrupted"]
    candidate_details: CandidateDetails
    screening_evaluation: ScreeningEvaluation
    recruiter_feedback: RecruiterFeedback
    missing_information: list[str] = Field(default_factory=list)
    call_metadata: CallMetadata

