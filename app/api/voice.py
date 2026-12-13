import json
import hmac
import logging
from urllib.parse import parse_qsl

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.api.security import token_for
from app.core.config import get_settings
from app.database import repository
from app.services.gemini_live import run_agent_stream

router = APIRouter(prefix="/api/voice", tags=["voice"])
logger = logging.getLogger(__name__)


@router.websocket("/exotel")
async def exotel_voice(websocket: WebSocket):
    await websocket.accept()
    try:
        # Exotel moves StreamUrl query values into start.custom_parameters rather
        # than passing them on the WebSocket handshake URL.
        while True:
            event = json.loads(await websocket.receive_text())
            if event.get("event") == "stop":
                return
            if event.get("event") == "start":
                break

        custom = event.get("start", {}).get("custom_parameters") or {}
        if isinstance(custom, str):
            custom = dict(parse_qsl(custom, keep_blank_values=True))
        if not isinstance(custom, dict):
            custom = {}
        screening_id = custom.get("screening_id")
        token = custom.get("token")
        if not screening_id:
            logger.warning(
                "Rejecting Exotel stream: screening_id missing from start.custom_parameters; keys received: %s",
                sorted(custom.keys()) if isinstance(custom, dict) else [],
            )
            await websocket.close(code=1008, reason="Missing screening ID")
            return
        if not token:
            logger.warning("Rejecting Exotel stream: token missing for screening %s", screening_id)
            await websocket.close(code=1008, reason="Missing stream token")
            return
        expected = token_for(screening_id, "stream")
        if not hmac.compare_digest(expected, token):
            logger.warning("Rejecting Exotel stream: invalid token for screening %s", screening_id)
            await websocket.close(code=1008, reason="Invalid stream authentication")
            return

        screening = repository.get_screening(screening_id)
        if not screening:
            logger.warning("Rejecting Exotel stream: screening %s not found", screening_id)
            await websocket.close(code=1008, reason="Unknown screening")
            return

        settings = get_settings()
        await run_agent_stream(
            websocket,
            screening,
            repository.get_questions(screening_id),
            settings.exotel_sample_rate,
            event,
        )
    except WebSocketDisconnect:
        return
    except Exception:
        logger.exception("Exotel voice session failed")
        try:
            await websocket.close(code=1011, reason="Voice session failed")
        except RuntimeError:
            pass
