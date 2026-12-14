from fastapi import APIRouter, HTTPException, Request

from app.api.security import require_token
from app.database import repository

router = APIRouter(prefix="/api/webhooks/twilio", tags=["Twilio webhooks"])


@router.post("/status/{screening_id}")
async def twilio_status(screening_id: str, request: Request, token: str | None = None):
    require_token(screening_id, "status", token)
    screening = repository.get_screening(screening_id)
    if not screening:
        raise HTTPException(status_code=404, detail="Screening not found")
    form = await request.form()
    call_sid = form.get("CallSid")
    status = form.get("CallStatus")
    if not call_sid or not status:
        raise HTTPException(status_code=400, detail="CallSid and CallStatus are required")
    if screening["call_sid"] and call_sid != screening["call_sid"]:
        raise HTTPException(status_code=409, detail="CallSid does not match this screening")
    status = str(status).lower()
    duration = form.get("CallDuration")
    terminal = {"completed", "failed", "busy", "no-answer", "canceled"}
    app_status = status if status in terminal else "in_call"
    repository.update_call(
        screening_id,
        call_status=status,
        status="completed" if status == "completed" else ("call_failed" if status in terminal else app_status),
        duration_seconds=int(duration) if duration and str(duration).isdigit() else None,
    )
    return {"accepted": True}
