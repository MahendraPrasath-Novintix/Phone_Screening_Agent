from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.api.security import token_for
from app.core.config import get_settings
from app.database import repository
from app.services.gemini_live import run_agent_stream

router = APIRouter(prefix="/api/voice", tags=["voice"])


@router.websocket("/exotel")
async def exotel_voice(websocket: WebSocket, screening_id: str = Query(...), token: str = Query(...)):
    expected = token_for(screening_id, "stream")
    import hmac
    if not hmac.compare_digest(expected, token):
        await websocket.close(code=1008, reason="Invalid stream authentication")
        return
    screening = repository.get_screening(screening_id)
    if not screening:
        await websocket.close(code=1008, reason="Unknown screening")
        return
    settings = get_settings()
    await websocket.accept()
    try:
        await run_agent_stream(websocket, screening, repository.get_questions(screening_id), settings.exotel_sample_rate)
    except WebSocketDisconnect:
        return
    except Exception:
        import logging
        logging.getLogger(__name__).exception("Exotel voice session failed")
        try:
            await websocket.close(code=1011, reason="Voice session failed")
        except RuntimeError:
            pass
