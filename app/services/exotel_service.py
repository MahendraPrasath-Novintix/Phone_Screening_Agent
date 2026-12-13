from urllib.parse import urlencode

import httpx

from app.core.config import get_settings


class ExotelConfigurationError(RuntimeError):
    pass


async def initiate_call(screening: dict, stream_token: str, status_token: str) -> dict:
    settings = get_settings()
    missing = [name for name, value in (
        ("EXOTEL_ACCOUNT_SID", settings.exotel_account_sid),
        ("EXOTEL_API_KEY", settings.exotel_api_key),
        ("EXOTEL_API_TOKEN", settings.exotel_api_token),
        ("EXOTEL_CALLER_ID", settings.exotel_caller_id),
        ("PUBLIC_BASE_URL", settings.public_base_url),
    ) if not value]
    if missing:
        raise ExotelConfigurationError(f"Missing Exotel configuration: {', '.join(missing)}")
    base = settings.public_base_url.rstrip("/")
    if not base.startswith("https://"):
        raise ExotelConfigurationError("PUBLIC_BASE_URL must use HTTPS for Exotel callbacks")
    stream_url = f"{base.replace('https://', 'wss://', 1)}/api/voice/exotel?{urlencode({'screening_id': screening['screening_id'], 'token': stream_token, 'sample-rate': settings.exotel_sample_rate})}"
    callback_url = f"{base}/api/webhooks/exotel/status/{screening['screening_id']}?{urlencode({'token': status_token})}"
    # The .json suffix asks Exotel for JSON. Without it, some accounts return
    # XML, which makes response.json() fail even when the call was accepted.
    url = f"{settings.exotel_api_base.rstrip('/')}/v1/Accounts/{settings.exotel_account_sid}/Calls/connect.json"
    form = {
        "From": screening["candidate_phone"],
        "CallerId": settings.exotel_caller_id,
        "StreamUrl": stream_url,
        "StreamType": "bidirectional",
        "StatusCallback": callback_url,
        "StatusCallbackEvents[]": ["answered", "terminal", "ringing"],
        "CustomField": screening["screening_id"],
    }
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            url,
            data=form,
            auth=(settings.exotel_api_key, settings.exotel_api_token),
            headers={"Accept": "application/json"},
        )
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as exc:
        content_type = response.headers.get("content-type", "unknown")
        raise RuntimeError(
            f"Exotel returned HTTP {response.status_code} with non-JSON content ({content_type})"
        ) from exc
    result = payload.get("Call", {})
    if not result.get("Sid"):
        raise RuntimeError("Exotel response did not include Call.Sid")
    return {"call_sid": result["Sid"], "call_status": result.get("Status", "queued")}
