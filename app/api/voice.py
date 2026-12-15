import json
import hmac
import logging
import re

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.api.security import token_for
from app.database import repository
from app.services.gemini_live import run_agent_stream

router = APIRouter(prefix="/api/voice", tags=["voice"])
logger = logging.getLogger(__name__)


def _extra_headers(event: dict) -> dict:
    """Parse Plivo's extra_headers (key=value pairs) from the start event."""
    raw = event.get("extra_headers") or event.get("start", {}).get("extra_headers") or {}
    if isinstance(raw, dict):
        return raw
    return dict(part.split("=", 1) for part in re.split(r"[;,&]", str(raw)) if "=" in part)


@router.websocket("/plivo")
async def plivo_voice(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            event = json.loads(await websocket.receive_text())
            if event.get("event") == "stop":
                return
            if event.get("event") == "start":
                break

        # The stream URL carries screening_id and token as query parameters.
        # Fall back to extra_headers in case the provider strips them.
        params = dict(websocket.query_params)
        extra = _extra_headers(event)
        screening_id = params.get("screening_id") or extra.get("screening_id")
        token = params.get("token") or extra.get("token")
        if not screening_id:
            logger.warning("Rejecting Plivo stream: screening_id missing")
            await websocket.close(code=1008, reason="Missing screening ID")
            return
        if not token:
            logger.warning("Rejecting Plivo stream: token missing for screening %s", screening_id)
            await websocket.close(code=1008, reason="Missing stream token")
            return
        expected = token_for(screening_id, "stream")
        if not hmac.compare_digest(expected, token):
            logger.warning("Rejecting Plivo stream: invalid token for screening %s", screening_id)
            await websocket.close(code=1008, reason="Invalid stream authentication")
            return

        screening = repository.get_screening(screening_id)
        if not screening:
            logger.warning("Rejecting Plivo stream: screening %s not found", screening_id)
            await websocket.close(code=1008, reason="Unknown screening")
            return

        await run_agent_stream(
            websocket,
            screening,
            repository.get_questions(screening_id),
            event,
        )
    except WebSocketDisconnect:
        return
    except Exception:
        logger.exception("Plivo voice session failed")
        try:
            await websocket.close(code=1011, reason="Voice session failed")
        except RuntimeError:
            pass
