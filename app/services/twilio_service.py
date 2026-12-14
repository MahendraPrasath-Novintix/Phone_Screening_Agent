import httpx
from xml.sax.saxutils import quoteattr

from app.core.config import get_settings


class TwilioConfigurationError(RuntimeError):
    pass


async def initiate_call(screening: dict, stream_token: str, status_token: str) -> dict:
    settings = get_settings()
    missing = [name for name, value in (
        ("TWILIO_ACCOUNT_SID", settings.twilio_account_sid),
        ("TWILIO_AUTH_TOKEN", settings.twilio_auth_token),
        ("TWILIO_FROM_NUMBER", settings.twilio_from_number),
        ("PUBLIC_BASE_URL", settings.public_base_url),
    ) if not value]
    if missing:
        raise TwilioConfigurationError(f"Missing Twilio configuration: {', '.join(missing)}")
    base = settings.public_base_url.rstrip("/")
    if not base.startswith("https://"):
        raise TwilioConfigurationError("PUBLIC_BASE_URL must use HTTPS for Twilio callbacks")

    # Twilio does not forward query strings on the <Stream> url, so identifiers
    # are passed as <Parameter> elements and arrive in start.customParameters.
    stream_url = f"{base.replace('https://', 'wss://', 1)}/api/voice/twilio"
    twiml = (
        "<Response><Connect>"
        f"<Stream url={quoteattr(stream_url)}>"
        f"<Parameter name=\"screening_id\" value={quoteattr(screening['screening_id'])}/>"
        f"<Parameter name=\"token\" value={quoteattr(stream_token)}/>"
        "</Stream></Connect></Response>"
    )
    callback_url = f"{base}/api/webhooks/twilio/status/{screening['screening_id']}?token={status_token}"
    url = f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Calls.json"
    form = {
        "To": screening["candidate_phone"],
        "From": settings.twilio_from_number,
        "Twiml": twiml,
        "StatusCallback": callback_url,
        "StatusCallbackMethod": "POST",
        "StatusCallbackEvent": ["initiated", "ringing", "answered", "completed"],
    }
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            url,
            data=form,
            auth=(settings.twilio_account_sid, settings.twilio_auth_token),
        )
    if response.status_code >= 400:
        try:
            detail = response.json().get("message") or response.text
        except ValueError:
            detail = response.text
        raise RuntimeError(f"Twilio returned HTTP {response.status_code}: {detail}")
    payload = response.json()
    if not payload.get("sid"):
        raise RuntimeError("Twilio response did not include a call sid")
    return {"call_sid": payload["sid"], "call_status": payload.get("status", "queued")}
