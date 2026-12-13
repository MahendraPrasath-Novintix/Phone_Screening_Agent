import logging

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.api.security import token_for
from app.core.config import get_settings
from app.database import repository
from app.services.gemini_live import run_agent_stream

router = APIRouter(prefix="/api/voice", tags=["voice"])
logger = logging.getLogger(__name__)


@router.websocket("/exotel")
async def exotel_voice(
    websocket: WebSocket,
    screening_id: str | None = Query(default=None),
    token: str | None = Query(default=None),
):
    if not screening_id:
        logger.warning(
            "Rejecting Exotel WebSocket: screening_id missing; query keys received: %s",
            sorted(websocket.query_params.keys()),
        )
        await websocket.close(code=1008, reason="Missing screening ID")
        return
    if not token:
        logger.warning("Rejecting Exotel WebSocket: stream token missing for screening %s", screening_id)
        await websocket.close(code=1008, reason="Missing stream token")
        return
    expected = token_for(screening_id, "stream")
    import hmac
    if not hmac.compare_digest(expected, token):
        logger.warning("Rejecting Exotel WebSocket: invalid stream token for screening %s", screening_id)
        await websocket.close(code=1008, reason="Invalid stream authentication")
        return
    screening = repository.get_screening(screening_id)
    if not screening:
        logger.warning("Rejecting Exotel WebSocket: screening %s not found", screening_id)
        await websocket.close(code=1008, reason="Unknown screening")
        return
    settings = get_settings()
    await websocket.accept()
    try:
        await run_agent_stream(websocket, screening, repository.get_questions(screening_id), settings.exotel_sample_rate)
    except WebSocketDisconnect:
        return
    except Exception:
        logger.exception("Exotel voice session failed")
        try:
            await websocket.close(code=1011, reason="Voice session failed")
        except RuntimeError:
            pass
