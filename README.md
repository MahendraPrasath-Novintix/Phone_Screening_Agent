# HireX AI Voice Screening Agent

FastAPI MVP for Novintix candidate phone screening. It uses Gemini Live for native two-way audio, Twilio Programmable Voice with Media Streams for outbound calls, LangChain for post-call extraction, Pydantic for report validation, and SQLite for initial persistence.

## Provider protocol checked for this implementation

- [Gemini Live API overview](https://ai.google.dev/gemini-api/docs/live) describes server-side sessions, input PCM16 mono at 16 kHz, output PCM16 mono at 24 kHz, audio transcription events, and interruption support. The implementation uses the Google GenAI Python SDK and defaults to the public model ID `gemini-3.1-flash-live-preview`; model access must be confirmed for the configured project.
- [Twilio Programmable Voice](https://www.twilio.com/docs/voice/api/call-resource) documents `POST /Calls.json` with HTTP Basic auth (Account SID / Auth Token), inline `Twiml`, and status callbacks.
- [Twilio Media Streams](https://www.twilio.com/docs/voice/media-streams/websocket-messages) documents JSON `connected`, `start`, `media`, `mark`, `clear`, and `stop` events. Audio is base64 mono 8 kHz mu-law (G.711); this app converts to/from PCM16 and resamples for Gemini. `<Parameter>` values arrive in `start.customParameters`.
- The status callback does not rely on Twilio request signatures; instead the app uses a per-screening HMAC bearer token in the callback URL and stream parameters, validates callback `CallSid`, and responds only to a known screening.

The stream URL must be publicly reachable over WSS and the status callback over HTTPS. A Twilio account with a voice-capable number (`TWILIO_FROM_NUMBER`) and permission to call the destination country (Geo Permissions) is required. Trial accounts can only call verified numbers.

## Setup

Requires Python 3.11 or newer.

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
Copy-Item .env.example .env
```

Set the keys and public deployment URL in `.env`:

- `GEMINI_API_KEY` for both Live conversation and LangChain extraction.
- `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, and `TWILIO_FROM_NUMBER` (E.164 Twilio number).
- `PUBLIC_BASE_URL` must be the public HTTPS origin. The app derives its WSS Media Stream URL from this value.
- `SECRET_KEY` must be a random secret with at least 32 characters. It signs per-screening callback and stream tokens.

Start the API:

```powershell
uvicorn app.main:app --reload
```

Start the Streamlit dashboard in a second terminal from the project folder:

```powershell
streamlit run frontend.py
```

Open the local URL printed by Streamlit (usually `http://localhost:8501`). It talks to the API at `http://127.0.0.1:8000` by default. To use a deployed API from your local frontend, set the backend URL in the same PowerShell terminal before starting Streamlit:

```powershell
$env:HIREX_API_URL = "https://<your-api-service>.onrender.com"
streamlit run frontend.py
```

Upload a PDF, check the candidate and phone number, then click **Place outbound call**. Use **Refresh call status** after the call; when a transcript is available, generate and download the recruiter report from the page.

### Deploy the API to Render

The included `render.yaml` is a Render Blueprint for both the FastAPI backend and Streamlit frontend. Push the project to a GitHub repository, then choose **New → Blueprint** in Render and connect that repository. Render reads both services' build and start commands, generates `SECRET_KEY`, and prompts for `GEMINI_API_KEY` and the Twilio credentials. The Blueprint maps `PUBLIC_BASE_URL` to the backend's Render URL and sets the frontend's `HIREX_API_URL` from that same backend URL, so no URL needs to be entered in the frontend UI or copied into its environment manually. Keep `.env` out of Git and enter credentials only in Render's environment-variable prompt/dashboard.

After deployment, open the `hirex-screening-frontend` service URL. Check the API at `https://<api-service>.onrender.com/health`. The default SQLite database is on the backend service's temporary filesystem; configure persistent storage before relying on stored screenings.

The SQLite database is created at `DATABASE_PATH` (default `./data/hirex.sqlite3`). Interactive API docs are at `/docs`; `/health` is a liveness check.

## API flow

1. `POST /api/screenings` with candidate and job details. Phone numbers must be E.164, such as a synthetic `+919876543210` number. Optional recruiter questions are accepted.
2. `POST /api/screenings/{screening_id}/call` places one outbound call. Repeated call requests are rejected.
3. Twilio posts updates to the per-screening callback URL and opens the WSS stream. The stream requires its HMAC token. The agent discloses its AI identity, confirms identity, asks whether now is convenient, and obtains consent before screening.
4. `POST /api/screenings/{screening_id}/evaluate` evaluates the transcript captured from Live API. To evaluate a supplied transcript, send `{"transcript":"..."}`. Unknowns remain null and are listed under `missing_information`.
5. `GET /api/screenings/{screening_id}` returns the record; `GET /api/screenings/{screening_id}/report` returns the validated report after evaluation.

### Upload a resume through the API

`POST /api/screenings/from-resume` accepts a text-based PDF (`multipart/form-data`, up to 10 MB and 30 pages), extracts selectable text with pdfplumber, looks for Indian mobile numbers, and creates a screening. The Streamlit dashboard is the easiest way to use it. The same endpoint is available in `/docs`; enter `job_id` and choose a PDF. The name is guessed from the resume header when possible; you can supply `candidate_name` or `phone_number` to correct extraction. If multiple Indian mobile numbers are found, choose the candidate's number explicitly. Scanned/image-only PDFs need OCR first. If no `candidate_id` is supplied, the service creates a local ID; it does not look up HireX.

The upload endpoint does **not** place a call. Review the returned name and number, then use `POST /api/screenings/{screening_id}/call` in `/docs` to place it. The agent still asks for the candidate's consent before conducting the screening. When the call ends, evaluate and retrieve the report using the endpoints above.

The main request shape is:

```json
{
  "candidate": {
    "candidate_id": "CAND-SYNTH-001",
    "name": "Alex Example",
    "phone_number": "+919876543210"
  },
  "job_id": "JOB-SYNTH-001",
  "job": {
    "title": "Backend Engineer",
    "description": "Synthetic role description",
    "required_skills": ["Python", "APIs"],
    "location": "Bengaluru",
    "ctc_min_lpa": 8,
    "ctc_max_lpa": 12
  }
}
```

Never place a real candidate call with synthetic phone numbers or data. Use synthetic data for local development. Supplied resume text/URL is stored in SQLite for the screening record but is not sent to Gemini or used as evidence in the report; the candidate must confirm screening details in the conversation. This MVP stores phone numbers, resume context, and transcripts as SQLite text; add access control, encryption, retention/deletion handling, and appropriate privacy/data processing review before real candidate use. Do not use Gemini Free Tier with real candidate information unless its data terms have been reviewed and approved. Reports support recruiter review and do not make hiring decisions.

## Current MVP boundaries

- Recruiter API endpoints are intended for a trusted development network. Add organization authentication and authorization before exposing them publicly.
- The service requires configured third-party credentials for live calls and evaluations. No keys, calls, caller IDs, or HireX integration are bundled.
- Outbound calls use Twilio Programmable Voice with Media Streams. Additional TwiML is needed for additional IVR, compliance greeting, or human transfer behavior.
- Gemini transcription events populate the transcript. Audio recordings are not enabled or stored by default.
- SQLite is the initial single-service store; move to managed PostgreSQL for multi-instance production deployments.
