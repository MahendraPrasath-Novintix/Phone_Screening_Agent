import httpx

from app.core.config import get_settings


class PlivoConfigurationError(RuntimeError):
    pass


def _number(value: str) -> str:
    # Plivo expects digits with country code; a leading "+" is not needed.
    return value.strip().lstrip("+")


async def initiate_call(screening: dict, answer_token: str, status_token: str) -> dict:
    settings = get_settings()
    missing = [name for name, value in (
        ("PLIVO_AUTH_ID", settings.plivo_auth_id),
        ("PLIVO_AUTH_TOKEN", settings.plivo_auth_token),
        ("PLIVO_FROM_NUMBER", settings.plivo_from_number),
        ("PUBLIC_BASE_URL", settings.public_base_url),
    ) if not value]
    if missing:
        raise PlivoConfigurationError(f"Missing Plivo configuration: {', '.join(missing)}")
    base = settings.public_base_url.rstrip("/")
    if not base.startswith("https://"):
        raise PlivoConfigurationError("PUBLIC_BASE_URL must use HTTPS for Plivo callbacks")

    screening_id = screening["screening_id"]
    # Plivo fetches XML from answer_url once the candidate picks up; that XML
    # opens the bidirectional audio stream (see app/api/webhooks.py).
    status_url = f"{base}/api/webhooks/plivo/status/{screening_id}?token={status_token}"
    body = {
        "from": _number(settings.plivo_from_number),
        "to": _number(screening["candidate_phone"]),
        "answer_url": f"{base}/api/webhooks/plivo/answer/{screening_id}?token={answer_token}",
        "answer_method": "POST",
        "ring_url": status_url,
        "ring_method": "POST",
        "hangup_url": status_url,
        "hangup_method": "POST",
    }
    url = f"https://api.plivo.com/v1/Account/{settings.plivo_auth_id}/Call/"
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(url, json=body, auth=(settings.plivo_auth_id, settings.plivo_auth_token))
    if response.status_code >= 400:
        try:
            detail = response.json().get("error") or response.text
        except ValueError:
            detail = response.text
        raise RuntimeError(f"Plivo returned HTTP {response.status_code}: {detail}")
    payload = response.json()
    call_uuid = payload.get("request_uuid")
    if isinstance(call_uuid, list):
        call_uuid = call_uuid[0] if call_uuid else None
    if not call_uuid:
        raise RuntimeError("Plivo response did not include request_uuid")
    return {"call_sid": call_uuid, "call_status": "queued"}
