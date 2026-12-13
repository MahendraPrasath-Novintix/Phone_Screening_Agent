import json
import os

import httpx
import streamlit as st


st.set_page_config(page_title="HireX | Voice Screening", page_icon="V", layout="wide")

st.markdown(
    """
    <style>
    .block-container {max-width: 1100px; padding-top: 2rem; padding-bottom: 3rem;}
    [data-testid="stMetric"] {background: #f5f7fb; padding: 1rem; border-radius: 12px;}
    div[data-testid="stForm"] {border: 1px solid #e6e9ef; border-radius: 14px; padding: 1.25rem;}
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("HireX Voice Screening")
st.caption("Upload a resume, review the detected contact details, then choose when to place the call.")

default_api = os.getenv("HIREX_API_URL", "http://127.0.0.1:8000")
api_url = st.sidebar.text_input("Backend API URL", value=default_api).strip().rstrip("/")
st.sidebar.caption("Start the FastAPI service in another terminal. Calls need configured Gemini and Exotel credentials.")


def api_request(method: str, path: str, *, timeout: float = 120, **kwargs):
    try:
        response = httpx.request(
            method,
            f"{api_url}{path}",
            timeout=httpx.Timeout(timeout, connect=20),
            **kwargs,
        )
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Could not reach the API at {api_url}: {exc}") from exc
    try:
        payload = response.json()
    except ValueError:
        payload = {"detail": response.text or "The API returned an empty response"}
    if not response.is_success:
        detail = payload.get("detail", payload)
        if isinstance(detail, dict):
            message = detail.get("message", json.dumps(detail, ensure_ascii=False))
            numbers = detail.get("phone_candidates")
            if numbers:
                st.session_state["phone_candidates"] = numbers
                message += ". Numbers found: " + ", ".join(numbers)
        else:
            message = str(detail)
        raise RuntimeError(message)
    return payload


if "screening" not in st.session_state:
    st.session_state.screening = None
if "phone_candidates" not in st.session_state:
    st.session_state.phone_candidates = []
if "report" not in st.session_state:
    st.session_state.report = None

with st.sidebar.form("load_screening"):
    existing_id = st.text_input("Load existing screening ID")
    load_existing = st.form_submit_button("Load screening")
if load_existing and existing_id.strip():
    try:
        record = api_request("GET", f"/api/screenings/{existing_id.strip()}")
        st.session_state.screening = {
            "screening_id": record["screening_id"],
            "candidate_id": record["candidate_id"],
            "candidate_name": record["candidate_name"],
            "phone_number": record["candidate_phone"],
            "job_id": record["job_id"],
            "status": record["status"],
        }
        st.session_state.record = record
        st.session_state.call = {"call_status": record.get("call_status")} if record.get("call_sid") else None
        try:
            st.session_state.report = api_request("GET", f"/api/screenings/{existing_id.strip()}/report")
        except RuntimeError:
            st.session_state.report = None
        st.success("Screening loaded.")
    except RuntimeError as exc:
        st.error(str(exc))

st.subheader("1. Create screening from a resume")
with st.form("resume_upload", clear_on_submit=False):
    resume_file = st.file_uploader("Candidate resume (PDF)", type=["pdf"])
    left, right = st.columns(2)
    with left:
        job_id = st.text_input("Job ID *", placeholder="JOB-001")
        job_title = st.text_input("Job title", placeholder="Backend Engineer")
        job_location = st.text_input("Job location", placeholder="Bengaluru")
    with right:
        candidate_name = st.text_input("Candidate name (optional correction)", placeholder="Leave blank to use the resume header")
        candidate_id = st.text_input("Candidate ID (optional)", placeholder="A local ID is created if blank")
        if st.session_state.phone_candidates:
            phone_override = st.selectbox(
                "Several phone numbers were found. Choose the candidate's number",
                [""] + st.session_state.phone_candidates,
            )
        else:
            phone_override = st.text_input("Phone number (optional correction)", placeholder="+919876543210")
    job_description = st.text_area("Job description (optional)", height=100)
    screening_questions_text = st.text_area(
        "Additional screening or technical questions (optional, one per line)",
        height=100,
        help="The agent asks these after consent, one at a time. Answers are summarized in the recruiter report.",
    )
    submitted = st.form_submit_button("Extract details and create screening", type="primary", use_container_width=True)

if submitted:
    if resume_file is None:
        st.error("Choose a PDF resume first.")
    elif not job_id.strip():
        st.error("Enter a job ID.")
    else:
        form_data = {
            "job_id": job_id.strip(),
            "screening_questions": screening_questions_text.strip(),
        }
        optional = {
            "job_title": job_title,
            "job_location": job_location,
            "job_description": job_description,
            "candidate_name": candidate_name,
            "candidate_id": candidate_id,
            "phone_number": phone_override,
        }
        form_data.update({key: value.strip() for key, value in optional.items() if value and value.strip()})
        with st.spinner("Reading the PDF and extracting candidate details..."):
            try:
                created = api_request(
                    "POST",
                    "/api/screenings/from-resume",
                    data=form_data,
                    files={"file": (resume_file.name, resume_file.getvalue(), "application/pdf")},
                )
                st.session_state.screening = created
                st.session_state.phone_candidates = []
                st.session_state.report = None
                st.session_state.record = None
                st.session_state.call = None
                st.success("Screening created. Review the details below before placing a call.")
            except RuntimeError as exc:
                st.error(str(exc))

screening = st.session_state.screening
if screening:
    st.divider()
    st.subheader("2. Review candidate and place the call")
    col1, col2, col3 = st.columns(3)
    col1.metric("Candidate", screening["candidate_name"])
    col2.metric("Phone", screening["phone_number"])
    col3.metric("Job", screening["job_id"])
    st.caption(f"Candidate ID: {screening['candidate_id']} | Screening ID: {screening['screening_id']}")

    if st.session_state.report is None:
        action_col, refresh_col = st.columns([1, 1])
        with action_col:
            if st.session_state.get("call"):
                st.info(f"Call requested: {st.session_state.call['call_status']}")
            elif st.button("Place outbound call", type="primary", use_container_width=True):
                with st.spinner("Requesting the call from Exotel..."):
                    try:
                        call = api_request("POST", f"/api/screenings/{screening['screening_id']}/call")
                        st.session_state.call = call
                        st.success(f"Call requested. Exotel status: {call['call_status']}")
                    except RuntimeError as exc:
                        st.error(str(exc))
        with refresh_col:
            if st.button("Refresh call status", use_container_width=True):
                try:
                    record = api_request("GET", f"/api/screenings/{screening['screening_id']}")
                    st.session_state.record = record
                    st.rerun()
                except RuntimeError as exc:
                    st.error(str(exc))

    record = st.session_state.get("record")
    if record:
        status_col, call_col = st.columns(2)
        status_col.info(f"Screening status: **{record['status']}**")
        call_col.info(f"Call status: **{record.get('call_status') or 'not started'}**")
        if record.get("transcript"):
            with st.expander("View captured transcript"):
                st.text(record["transcript"])
            if st.button("Generate recruiter report", type="primary"):
                with st.spinner("Evaluating the transcript..."):
                    try:
                        st.session_state.report = api_request(
                            "POST",
                            f"/api/screenings/{screening['screening_id']}/evaluate",
                            timeout=300,
                        )
                        st.rerun()
                    except RuntimeError as exc:
                        st.error(str(exc))

if st.session_state.report:
    report = st.session_state.report
    st.divider()
    st.subheader("3. Recruiter report")
    feedback = report.get("recruiter_feedback", {})
    details = report.get("candidate_details", {})
    evaluation = report.get("screening_evaluation", {})
    communication = evaluation.get("communication", {})
    technical_responses = evaluation.get("technical_responses", [])

    st.markdown("#### AI screening summary")
    st.markdown(feedback.get("summary", "No summary available."))
    comm_col, strengths_col = st.columns(2)
    comm_col.info(f"Communication: **{communication.get('rating', 'not assessed').replace('_', ' ').title()}**")
    if communication.get("evidence"):
        comm_col.caption(f"Transcript evidence: \"{communication['evidence']}\"")
    strengths_col.markdown("**Observed communication strengths**")
    if communication.get("strengths"):
        for strength in communication["strengths"]:
            strengths_col.markdown(f"- {strength}")
    else:
        strengths_col.caption("No specific communication strengths were supported by transcript evidence.")

    st.markdown("#### Screening question answers")
    if technical_responses:
        for index, answer in enumerate(technical_responses, start=1):
            with st.expander(f"Question {index}: {answer.get('question', 'Screening question')}"):
                st.write(answer.get("answer_summary") or "No answer was captured for this question.")
                if answer.get("evidence"):
                    st.caption(f"Transcript evidence: “{answer['evidence']}”")
    else:
        st.info("No additional recruiter or technical questions were configured for this call.")

    st.markdown(f"**Suggested next step:** {feedback.get('recommended_next_step', 'Recruiter review')}")

    if "report_form_version" not in st.session_state:
        st.session_state.report_form_version = 0
    form_version = st.session_state.report_form_version
    form_key = f"recruiter_report_{form_version}"
    with st.form(form_key):
        st.markdown("#### Candidate details and recruiter notes")
        field_keys = {
            "current_company": f"current_company_{form_version}",
            "role_responsibilities": f"role_responsibilities_{form_version}",
            "relevant_experience": f"relevant_experience_{form_version}",
            "project_highlight": f"project_highlight_{form_version}",
            "native_location": f"native_location_{form_version}",
            "preferred_location": f"preferred_location_{form_version}",
            "notice_period_days": f"notice_period_days_{form_version}",
            "current_ctc_lpa": f"current_ctc_lpa_{form_version}",
            "expected_ctc_lpa": f"expected_ctc_lpa_{form_version}",
            "notice_period_remarks": f"notice_period_remarks_{form_version}",
            "ctc_remarks": f"ctc_remarks_{form_version}",
        }

        left, right = st.columns(2)
        with left:
            current_company = st.text_input("Current Company", details.get("current_company") or "", key=field_keys["current_company"])
            native_location = st.text_input("Native Location", details.get("native_location") or "", key=field_keys["native_location"])
            preferred_location = st.text_input("Preferred Location", details.get("preferred_location") or "", key=field_keys["preferred_location"])
            current_ctc = st.text_input("Current CTC (LPA)", "" if details.get("current_ctc_lpa") is None else str(details["current_ctc_lpa"]), key=field_keys["current_ctc_lpa"])
            notice_remarks = st.text_input("Notice Period Remarks", details.get("notice_period_remarks") or "", key=field_keys["notice_period_remarks"])
        with right:
            notice_days = st.text_input("Notice Period (days)", "" if details.get("notice_period_days") is None else str(details["notice_period_days"]), key=field_keys["notice_period_days"])
            expected_ctc = st.text_input("Expected CTC (LPA)", "" if details.get("expected_ctc_lpa") is None else str(details["expected_ctc_lpa"]), key=field_keys["expected_ctc_lpa"])
            ctc_remarks = st.text_input("CTC Remarks", details.get("ctc_remarks") or "", key=field_keys["ctc_remarks"])

        role_responsibilities = st.text_area("Role and Responsibilities", details.get("role_responsibilities") or "", key=field_keys["role_responsibilities"])
        relevant_experience = st.text_area("Relevant Experience", details.get("relevant_experience") or "", key=field_keys["relevant_experience"])
        project_highlight = st.text_area("Project Highlight", details.get("project_highlight") or "", key=field_keys["project_highlight"])

        edited_technical_answers = []
        for index, answer in enumerate(technical_responses):
            summary = st.text_area(
                f"Candidate's answer to: {answer.get('question', 'Screening question')}",
                answer.get("answer_summary") or "",
                key=f"technical_answer_{form_version}_{index}",
                height=90,
            )
            edited_technical_answers.append(summary)

        communication_strengths = st.text_area(
            "Observed Communication Strengths (one per line)",
            "\n".join(communication.get("strengths", [])),
            key=f"communication_strengths_{form_version}",
        )
        feedback_summary = st.text_area(
            "Recruiter Feedback / Summary",
            feedback.get("summary", ""),
            key=f"feedback_summary_{form_version}",
            height=120,
        )
        feedback_strengths = st.text_area(
            "Other Strengths (one per line)",
            "\n".join(feedback.get("strengths", [])),
            key=f"feedback_strengths_{form_version}",
        )
        feedback_concerns = st.text_area(
            "Concerns or Follow-up Areas (one per line)",
            "\n".join(feedback.get("concerns", [])),
            key=f"feedback_concerns_{form_version}",
        )
        recommended_next_step = st.text_input(
            "Suggested Next Step",
            feedback.get("recommended_next_step", "Recruiter review"),
            key=f"recommended_next_step_{form_version}",
        )

        save_clicked, cancel_clicked = st.columns([1, 1])
        with save_clicked:
            save_report = st.form_submit_button("Save changes", type="primary", use_container_width=True)
        with cancel_clicked:
            cancel_report = st.form_submit_button("Cancel", use_container_width=True)

    if cancel_report:
        st.session_state.report_form_version += 1
        st.rerun()

    if save_report:
        updated = json.loads(json.dumps(report))
        numeric_values = {}
        parse_error = None
        for key, raw, label, converter in (
            ("notice_period_days", notice_days, "Notice period", int),
            ("current_ctc_lpa", current_ctc, "Current CTC", float),
            ("expected_ctc_lpa", expected_ctc, "Expected CTC", float),
        ):
            if raw.strip():
                try:
                    numeric_values[key] = converter(raw.strip())
                except ValueError:
                    parse_error = f"{label} must be a valid number."
                    break
            else:
                numeric_values[key] = None
        if parse_error:
            st.error(parse_error)
        else:
            edited_values = {
                "current_company": current_company,
                "role_responsibilities": role_responsibilities,
                "relevant_experience": relevant_experience,
                "project_highlight": project_highlight,
                "native_location": native_location,
                "preferred_location": preferred_location,
                "notice_period_remarks": notice_remarks,
                "ctc_remarks": ctc_remarks,
                **numeric_values,
            }
            for key, value in edited_values.items():
                normalized = value.strip() if isinstance(value, str) else value
                old_value = updated["candidate_details"].get(key)
                if normalized != old_value:
                    updated["candidate_details"]["evidence"].pop(key, None)
                updated["candidate_details"][key] = (normalized or None) if isinstance(normalized, str) else normalized

            updated["screening_evaluation"]["communication"]["strengths"] = [
                line.strip() for line in communication_strengths.splitlines() if line.strip()
            ]
            updated["screening_evaluation"]["technical_responses"] = [
                {
                    **answer,
                    "answer_summary": summary.strip() or None,
                    "evidence": answer.get("evidence") if summary.strip() == (answer.get("answer_summary") or "") else None,
                }
                for answer, summary in zip(technical_responses, edited_technical_answers)
            ]
            updated["recruiter_feedback"]["summary"] = feedback_summary.strip()
            updated["recruiter_feedback"]["strengths"] = [
                line.strip() for line in feedback_strengths.splitlines() if line.strip()
            ]
            updated["recruiter_feedback"]["concerns"] = [
                line.strip() for line in feedback_concerns.splitlines() if line.strip()
            ]
            updated["recruiter_feedback"]["recommended_next_step"] = recommended_next_step.strip()
            with st.spinner("Saving recruiter report..."):
                try:
                    st.session_state.report = api_request(
                        "PUT",
                        f"/api/screenings/{screening['screening_id']}/report",
                        json=updated,
                    )
                    st.session_state.report_form_version += 1
                    st.success("Recruiter report saved.")
                    st.rerun()
                except RuntimeError as exc:
                    st.error(str(exc))

    st.download_button(
        "Download report JSON",
        data=json.dumps(st.session_state.report, ensure_ascii=False, indent=2),
        file_name=f"hirex-screening-{screening['screening_id']}.json",
        mime="application/json",
    )
