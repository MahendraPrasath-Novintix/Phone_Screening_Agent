from urllib.parse import urlencode
from xml.sax.saxutils import escape

from fastapi import APIRouter, HTTPException, Request, Response

from app.api.security import require_token, token_for
from app.core.config import get_settings
from app.database import repository

router = APIRouter(prefix="/api/webhooks/plivo", tags=["Plivo webhooks"])

TERMINAL = {"completed", "failed", "busy", "no-answer", "timeout", "cancel", "canceled"}


async def _params(request: Request) -> dict:
    data = dict(request.query_params)
    if request.method == "POST":
        data.update({k: v for k, v in (await request.form()).items()})
    return data


@router.api_route("/answer/{screening_id}", methods=["GET", "POST"])
async def plivo_answer(screening_id: str, request: Request, token: str | None = None):
    """Plivo fetches this XML when the candidate answers; it opens the audio stream."""
    require_token(screening_id, "answer", token)
    if not repository.get_screening(screening_id):
        raise HTTPException(status_code=404, detail="Screening not found")
    base = (get_settings().public_base_url or "").rstrip("/")
    query = urlencode({"screening_id": screening_id, "token": token_for(screening_id, "stream")})
    stream_url = f"{base.replace('https://', 'wss://', 1)}/api/voice/plivo?{query}"
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?><Response>'
        '<Stream bidirectional="true" keepCallAlive="true" contentType="audio/x-mulaw;rate=8000">'
        f"{escape(stream_url)}</Stream></Response>"
    )
    return Response(content=xml, media_type="text/xml")


@router.api_route("/status/{screening_id}", methods=["GET", "POST"])
async def plivo_status(screening_id: str, request: Request, token: str | None = None):
    require_token(screening_id, "status", token)
    screening = repository.get_screening(screening_id)
    if not screening:
        raise HTTPException(status_code=404, detail="Screening not found")
    form = await _params(request)
    call_sid = form.get("CallUUID")
    status = form.get("CallStatus")
    if not call_sid or not status:
        raise HTTPException(status_code=400, detail="CallUUID and CallStatus are required")
    if screening["call_sid"] and call_sid != screening["call_sid"]:
        raise HTTPException(status_code=409, detail="CallUUID does not match this screening")
    status = str(status).lower()
    duration = form.get("Duration")
    repository.update_call(
        screening_id,
        call_status=status,
        status="completed" if status == "completed" else ("call_failed" if status in TERMINAL else "in_call"),
        duration_seconds=int(duration) if duration and str(duration).isdigit() else None,
    )
    return {"accepted": True}
