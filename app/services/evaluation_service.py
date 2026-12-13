from langchain_google_genai import ChatGoogleGenerativeAI

from app.core.config import get_settings
from app.database import repository
from app.schemas.evaluation import ScreeningReport, TechnicalResponse


FIELD_NAMES = {
    "current_company": "current company",
    "role_responsibilities": "role and responsibilities",
    "relevant_experience": "relevant experience",
    "project_highlight": "project, contribution, and outcome",
    "native_location": "native location",
    "preferred_location": "preferred location",
    "notice_period_days": "notice period in days",
    "current_ctc_lpa": "current CTC in LPA",
    "expected_ctc_lpa": "expected CTC in LPA",
    "notice_period_remarks": "notice period flexibility",
    "ctc_remarks": "compensation flexibility",
    "candidate_interest": "interest in opportunities",
}


def _has_transcript_evidence(transcript: str, excerpt: str | None) -> bool:
    if not excerpt:
        return False
    normalize = lambda value: " ".join(value.casefold().split())
    return normalize(excerpt) in normalize(transcript)


async def evaluate(screening: dict, transcript: str) -> ScreeningReport:
    settings = get_settings()
    screening_questions = repository.get_questions(screening["screening_id"])
    if not settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY is required for LangChain evaluation")
    llm = ChatGoogleGenerativeAI(
        model=settings.gemini_evaluation_model,
        google_api_key=settings.gemini_api_key,
        temperature=0,
    )
    structured = llm.with_structured_output(ScreeningReport)
    prompt = f"""Extract and evaluate this Novintix candidate screening transcript.
Return only information directly supported by the transcript. Never infer facts from a
resume or job requirements. Summarize role_responsibilities, relevant_experience, and
project_highlight as concise factual notes, not assessments or scores. Use null for
unknown/declined/unclear fields. Numeric CTC values
must be annual LPA; convert monthly amounts only when the candidate clearly says they are
monthly salary (annualize as monthly*12/100000). Convert weeks to days and a stated month to
30 days only as an approximate conversion, and note that in the evidence. Evidence values
must be short verbatim transcript excerpts for every non-null candidate detail. Do not use
accent, native location, or other irrelevant personal traits to evaluate a person. Communication
strengths must describe observable answer clarity only and cite one short transcript excerpt
in communication.evidence. For each configured screening question, add one technical_responses
item in the same order with the question, a concise factual answer summary, and a short verbatim
evidence excerpt. Do not score correctness or infer technical ability; use null answer_summary
and evidence if unanswered. With no configured questions, return an empty technical_responses
list. Recruiter feedback summary should briefly cover the candidate's stated background,
communication observations, and factual response themes. Do not make a hiring decision or claim
technical suitability. If consent was refused, mark declined;
if the transcript shows a call ended before screening could be completed, mark interrupted or
incomplete. Mark completed only when the conversation reached a polite close after screening.
Include every unknown requested field in missing_information. Recruiter feedback should be
brief and evidence-based. Its recommended_next_step should be a neutral recruiter action,
not an automated hiring decision.

Candidate identity supplied by API (do not alter): {screening['candidate_name']}
Candidate ID (do not alter): {screening['candidate_id']}
Job ID (do not alter): {screening['job_id']}
Job context (for alignment only; do not treat as candidate facts): {screening['job']}
Call status: {screening.get('call_status') or screening.get('status')}
Call duration seconds: {screening.get('duration_seconds')}
Configured screening questions: {screening_questions}

Transcript:
{transcript}
"""
    report = await structured.ainvoke(prompt)
    if not isinstance(report, ScreeningReport):
        report = ScreeningReport.model_validate(report)
    report.candidate_name = screening["candidate_name"]
    report.candidate_id = screening["candidate_id"]
    report.job_id = screening["job_id"]
    # Discard extracted values that do not include a transcript quote. This
    # prevents unsupported model output from becoming a candidate fact.
    for key in FIELD_NAMES:
        value = getattr(report.candidate_details, key)
        excerpt = report.candidate_details.evidence.get(key)
        if value is not None and not _has_transcript_evidence(transcript, excerpt):
            setattr(report.candidate_details, key, "unknown" if key == "candidate_interest" else None)
            report.candidate_details.evidence.pop(key, None)
        elif excerpt and not _has_transcript_evidence(transcript, excerpt):
            report.candidate_details.evidence.pop(key, None)
    communication = report.screening_evaluation.communication
    if communication.evidence and not _has_transcript_evidence(transcript, communication.evidence):
        communication.evidence = None
        communication.strengths = []
        communication.rating = "not_assessed"
    elif not communication.evidence:
        communication.strengths = []

    technical_answers = report.screening_evaluation.technical_responses
    report.screening_evaluation.technical_responses = []
    for index, question in enumerate(screening_questions):
        answer = technical_answers[index] if index < len(technical_answers) else None
        evidence = answer.evidence if answer else None
        summary = answer.answer_summary if answer else None
        if not evidence or not _has_transcript_evidence(transcript, evidence):
            evidence = None
            summary = None
        report.screening_evaluation.technical_responses.append(
            TechnicalResponse(question=question, answer_summary=summary, evidence=evidence)
        )
    report.call_metadata.call_status = screening.get("call_status") or screening.get("status")
    report.call_metadata.duration_seconds = screening.get("duration_seconds")
    report.call_metadata.transcript_available = bool(transcript.strip())
    missing = set(report.missing_information)
    for key, label in FIELD_NAMES.items():
        value = getattr(report.candidate_details, key)
        if value is None or value == "unknown":
            missing.add(label)
    for answer in report.screening_evaluation.technical_responses:
        if not answer.answer_summary:
            missing.add(f"Answer to screening question: {answer.question}")
    report.missing_information = sorted(missing)
    repository.save_report(screening["screening_id"], report.model_dump(mode="json"), report.screening_status)
    return report
