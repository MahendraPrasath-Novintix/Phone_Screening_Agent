import uuid

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from app.api.security import token_for
from app.core.config import get_settings
from app.database import repository
from app.schemas.evaluation import ScreeningReport
from app.schemas.screening import CallResult, ResumeScreeningCreated, ScreeningCreate, ScreeningCreated, ScreeningRecord, TranscriptEvaluationRequest
from app.services.evaluation_service import evaluate
from app.services.exotel_service import ExotelConfigurationError, initiate_call
from app.services.resume_service import ResumeExtractionError, extract_resume, suggest_name

router = APIRouter(prefix="/api/screenings", tags=["screenings"])


@router.post("", response_model=ScreeningCreated, status_code=201)
def create_screening(payload: ScreeningCreate):
    screening_id = str(uuid.uuid4())
    screening = repository.create_screening({
        "screening_id": screening_id,
        "candidate_id": payload.candidate.candidate_id,
        "candidate_name": payload.candidate.name,
        "candidate_phone": payload.candidate.phone_number,
        "job_id": payload.job_id,
        "job": payload.job.model_dump(mode="json"),
        "questions": payload.screening_questions,
        "candidate_context": {
            "resume_text": payload.candidate.resume_text,
            "resume_url": str(payload.candidate.resume_url) if payload.candidate.resume_url else None,
        },
    })
    return ScreeningCreated(screening_id=screening_id, status=screening["status"], created_at=screening["created_at"])


@router.post("/from-resume", response_model=ResumeScreeningCreated, status_code=201)
async def create_screening_from_resume(
    file: UploadFile = File(..., description="Text based candidate resume PDF, up to 10 MB"),
    job_id: str = Form(..., min_length=1, max_length=128),
    job_title: str | None = Form(default=None, max_length=200),
    job_location: str | None = Form(default=None, max_length=200),
    job_description: str | None = Form(default=None),
    screening_questions: str | None = Form(default=None, max_length=5000, description="Optional recruiter or technical questions, one per line"),
    candidate_name: str | None = Form(default=None, max_length=200, description="Optional correction for resume name extraction"),
    phone_number: str | None = Form(default=None, description="Optional phone override in E.164 format"),
    candidate_id: str | None = Form(default=None, max_length=128, description="Optional HireX candidate ID; otherwise a local ID is created"),
):
    if file.content_type not in ("application/pdf", "application/octet-stream"):
        raise HTTPException(status_code=415, detail="Upload a PDF file")
    pdf_bytes = await file.read(10 * 1024 * 1024 + 1)
    try:
        resume_text, phone_candidates = extract_resume(pdf_bytes)
    except ResumeExtractionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if phone_number:
        import re
        if not re.fullmatch(r"\+[1-9]\d{7,14}", phone_number):
            raise HTTPException(status_code=422, detail="phone_number must be in E.164 format, such as +919876543210")
        chosen_phone = phone_number
    elif len(phone_candidates) == 1:
        chosen_phone = phone_candidates[0]
    elif not phone_candidates:
        raise HTTPException(status_code=422, detail="No Indian mobile number found. Supply phone_number in E.164 format")
    else:
        raise HTTPException(status_code=422, detail={
            "message": "Multiple Indian mobile numbers found. Supply the candidate's phone_number explicitly",
            "phone_candidates": phone_candidates,
        })
    name = (candidate_name or suggest_name(resume_text) or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="Could not confidently find the candidate name. Supply candidate_name")
    questions = [line.strip() for line in (screening_questions or "").splitlines() if line.strip()]
    if len(questions) > 10 or any(len(question) > 500 for question in questions):
        raise HTTPException(status_code=422, detail="Enter at most 10 screening questions, each no longer than 500 characters")
    new_id = candidate_id or f"CAND-{uuid.uuid4().hex[:12].upper()}"
    screening_id = str(uuid.uuid4())
    screening = repository.create_screening({
        "screening_id": screening_id,
        "candidate_id": new_id,
        "candidate_name": name,
        "candidate_phone": chosen_phone,
        "job_id": job_id,
        "job": {"title": job_title, "location": job_location, "description": job_description,
                "required_skills": [], "ctc_min_lpa": None, "ctc_max_lpa": None},
        "questions": questions,
        "candidate_context": {"resume_text": resume_text, "resume_filename": file.filename},
    })
    return ResumeScreeningCreated(
        screening_id=screening_id, status=screening["status"], candidate_id=new_id,
        candidate_name=name, phone_number=chosen_phone,
        extracted_phone_candidates=phone_candidates, job_id=job_id,
    )


@router.post("/{screening_id}/call", response_model=CallResult)
async def call_candidate(screening_id: str):
    screening = repository.get_screening(screening_id)
    if not screening:
        raise HTTPException(status_code=404, detail="Screening not found")
    if screening["call_sid"]:
        raise HTTPException(status_code=409, detail="A call has already been initiated for this screening")
    # Ensure the stream is published only on the supported Exotel rates.
    rate = get_settings().exotel_sample_rate
    if rate not in (8000, 16000, 24000):
        raise HTTPException(status_code=503, detail="EXOTEL_SAMPLE_RATE must be 8000, 16000, or 24000")
    try:
        result = await initiate_call(
            screening,
            token_for(screening_id, "stream"),
            token_for(screening_id, "status"),
        )
    except ExotelConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Exotel call request failed: {exc}") from exc
    repository.update_call(screening_id, call_sid=result["call_sid"], call_status=result["call_status"], status="calling")
    return CallResult(screening_id=screening_id, call_sid=result["call_sid"], call_status=result["call_status"])


@router.post("/{screening_id}/evaluate", response_model=ScreeningReport)
async def evaluate_screening(screening_id: str, payload: TranscriptEvaluationRequest | None = None):
    screening = repository.get_screening(screening_id)
    if not screening:
        raise HTTPException(status_code=404, detail="Screening not found")
    transcript = payload.transcript if payload else screening["transcript"]
    if not transcript.strip():
        raise HTTPException(status_code=422, detail="A non-empty transcript is required")
    if payload:
        repository.replace_transcript(screening_id, transcript)
        screening["transcript"] = transcript
    try:
        return await evaluate(screening, transcript)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Evaluation failed: {exc}") from exc


@router.get("/{screening_id}", response_model=ScreeningRecord)
def get_screening(screening_id: str):
    screening = repository.get_screening(screening_id)
    if not screening:
        raise HTTPException(status_code=404, detail="Screening not found")
    return ScreeningRecord(**screening)


@router.get("/{screening_id}/report", response_model=ScreeningReport)
def get_report(screening_id: str):
    if not repository.get_screening(screening_id):
        raise HTTPException(status_code=404, detail="Screening not found")
    report = repository.get_report(screening_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report is not available; run evaluation first")
    return ScreeningReport.model_validate(report)


@router.put("/{screening_id}/report", response_model=ScreeningReport)
def update_report(screening_id: str, payload: ScreeningReport):
    screening = repository.get_screening(screening_id)
    if not screening:
        raise HTTPException(status_code=404, detail="Screening not found")
    if not repository.get_report(screening_id):
        raise HTTPException(status_code=404, detail="Report is not available; run evaluation first")
    payload.candidate_name = screening["candidate_name"]
    payload.candidate_id = screening["candidate_id"]
    payload.job_id = screening["job_id"]
    repository.save_report(
        screening_id,
        payload.model_dump(mode="json"),
        payload.screening_status,
    )
    return payload
