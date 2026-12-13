import asyncio
import json
import logging

from google import genai
from google.genai import types

from app.agents.screening_prompt import screening_prompt
from app.core.config import get_settings
from app.database import repository
from app.services.audio_service import b64, exotel_audio, packetize, resample_pcm16le

logger = logging.getLogger(__name__)


async def run_agent_stream(
    websocket,
    screening: dict,
    questions: list[str],
    expected_rate: int,
    start_event: dict,
) -> None:
    settings = get_settings()
    if not settings.gemini_api_key:
        await websocket.close(code=1011, reason="Gemini API is not configured")
        return
    client = genai.Client(api_key=settings.gemini_api_key, http_options={"api_version": "v1beta"})
    start = start_event.get("start", {})
    stream_sid = start.get("stream_sid") or start_event.get("stream_sid")
    media_format = start.get("media_format", {})
    rate = int(media_format.get("sample_rate", expected_rate))
    if rate not in (8000, 16000, 24000):
        raise ValueError(f"Unsupported Exotel sample rate: {rate}")
    async with client.aio.live.connect(
        model=settings.gemini_live_model,
        config={
            "response_modalities": ["AUDIO"],
            "system_instruction": screening_prompt(screening["candidate_name"], screening["job"], questions),
            "input_audio_transcription": {},
            "output_audio_transcription": {},
        },
    ) as session:
        async def receive_exotel():
            nonlocal stream_sid, rate
            while True:
                raw = await websocket.receive_text()
                event = json.loads(raw)
                kind = event.get("event")
                if kind == "media":
                    payload = event.get("media", {}).get("payload") or event.get("media", {}).get("chunk")
                    if payload:
                        pcm = exotel_audio(payload)
                        pcm16 = resample_pcm16le(pcm, rate, 16000)
                        await session.send_realtime_input(audio=types.Blob(data=pcm16, mime_type="audio/pcm;rate=16000"))
                elif kind == "stop":
                    break

        async def receive_gemini():
            output_buffer = bytearray()
            # The SDK's receive() iterator ends at turn_complete; keep consuming
            # subsequent turns for the lifetime of the Live session.
            while True:
                async for response in session.receive():
                    content = response.server_content
                    if content:
                        incoming = getattr(content, "input_transcription", None)
                        outgoing = getattr(content, "output_transcription", None)
                        if incoming and incoming.text:
                            repository.append_transcript(screening["screening_id"], "Candidate", incoming.text)
                        if outgoing and outgoing.text:
                            repository.append_transcript(screening["screening_id"], "Agent", outgoing.text)
                        for part in (content.model_turn.parts if content.model_turn else []):
                            if part.inline_data and part.inline_data.data:
                                output_buffer.extend(resample_pcm16le(part.inline_data.data, 24000, rate))
                        if stream_sid and len(output_buffer) >= 3200:
                            send_size = len(output_buffer) - (len(output_buffer) % 320)
                            ready = bytes(output_buffer[:send_size])
                            del output_buffer[:send_size]
                            for packet in packetize(ready):
                                await websocket.send_text(json.dumps({"event": "media", "stream_sid": stream_sid, "media": {"payload": b64(packet)}}))
                        if content.interrupted:
                            output_buffer.clear()
                            if stream_sid:
                                await websocket.send_text(json.dumps({"event": "clear", "stream_sid": stream_sid}))
                        if content.turn_complete and output_buffer and stream_sid:
                            for packet in packetize(bytes(output_buffer)):
                                await websocket.send_text(json.dumps({"event": "media", "stream_sid": stream_sid, "media": {"payload": b64(packet)}}))
                            output_buffer.clear()

        await session.send_realtime_input(
            text="Begin the call with the required AI identity disclosure, verify the candidate's identity, and ask if this is a convenient time. Do not begin screening until they clearly consent."
        )
        tasks = [asyncio.create_task(receive_exotel()), asyncio.create_task(receive_gemini())]
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            error = task.exception()
            if error:
                logger.error(
                    "Voice stream ended with an error",
                    exc_info=(type(error), error, error.__traceback__),
                )
