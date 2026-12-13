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
    submitted = st.form_submit_button("Extract details and create screening", type="primary", use_container_width=True)

if submitted:
    if resume_file is None:
        st.error("Choose a PDF resume first.")
    elif not job_id.strip():
        st.error("Enter a job ID.")
    else:
        form_data = {"job_id": job_id.strip()}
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
    st.markdown(f"**Summary**\n\n{feedback.get('summary', 'No summary available.')}")
    st.markdown(f"**Recommended next step:** {feedback.get('recommended_next_step', 'Recruiter review')}")
    with st.expander("Candidate details and evaluation", expanded=True):
        st.json(report)
    st.download_button(
        "Download report JSON",
        data=json.dumps(report, ensure_ascii=False, indent=2),
        file_name=f"hirex-screening-{screening['screening_id']}.json",
        mime="application/json",
    )
