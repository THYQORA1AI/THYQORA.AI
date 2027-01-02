import asyncio
import hmac
import json
import os

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.error_log import record_error

router = APIRouter()

DEFAULT_ALLOWED_ORIGINS = "https://localhost,capacitor://localhost,http://localhost:8000,http://127.0.0.1:8000"

_active_connections = 0


def _positive_int(name: str, default: int) -> int:
    try:
        value = int(os.getenv(name, ""))
    except ValueError:
        return default
    return value if value > 0 else default


def _origin_allowed(origin: str | None) -> bool:
    allowed = os.getenv("THYQORA_ALLOWED_ORIGINS", DEFAULT_ALLOWED_ORIGINS).split(",")
    return bool(origin) and origin != "*" and origin in {item.strip().rstrip("/") for item in allowed}


async def _receive_message(websocket: WebSocket, max_bytes: int) -> dict | None:
    """Return the next JSON object, or close the socket and return None."""
    event = await websocket.receive()
    if event["type"] == "websocket.disconnect":
        return None
    raw = event.get("text")
    if raw is None:
        await websocket.close(code=1003)
        return None
    if len(raw.encode("utf-8")) > max_bytes:
        await websocket.close(code=1009)
        return None
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        await websocket.close(code=1003)
        return None
    return data


async def _authenticate(websocket: WebSocket, api_token: str, max_bytes: int) -> bool:
    try:
        data = await asyncio.wait_for(
            _receive_message(websocket, max_bytes),
            timeout=_positive_int("THYQORA_VOICE_WS_AUTH_TIMEOUT", 5),
        )
    except asyncio.TimeoutError:
        await websocket.close(code=1008)
        return False
    if data is None:
        return False
    token = data.get("token")
    # The token travels in the first frame, never in the URL, so it stays out of access logs.
    if data.get("type") != "auth" or not isinstance(token, str) or not hmac.compare_digest(
        token.encode("utf-8", errors="replace"), api_token.encode("utf-8")
    ):
        record_error("auth", "unauthorized_voice_ws_attempt")
        await websocket.close(code=1008)
        return False
    return True


@router.websocket("/ws/voice/{session_id}")
async def voice_stream(websocket: WebSocket, session_id: str):
    global _active_connections
    api_token = os.getenv("THYQORA_API_TOKEN", "").strip()
    enabled = os.getenv("THYQORA_ENABLE_VOICE_WS", "").strip().lower() == "true"
    # Closing before accept() rejects the handshake with HTTP 403.
    if not enabled or not api_token or not _origin_allowed(websocket.headers.get("origin")):
        await websocket.close(code=1008)
        return
    if _active_connections >= _positive_int("THYQORA_VOICE_WS_MAX_CONNECTIONS", 10):
        await websocket.close(code=1013)
        return
    _active_connections += 1

    speaking_task: asyncio.Task | None = None
    async def stream_reply(text: str):
        chunks = [p.strip() for p in text.split("،") if p.strip()] or [text]
        for idx, chunk in enumerate(chunks):
            await websocket.send_json({"type": "audio_chunk", "index": idx, "text": chunk})
            await asyncio.sleep(0.05)
        await websocket.send_json({"type": "speaking_done"})
    try:
        await websocket.accept()
        max_bytes = _positive_int("THYQORA_VOICE_WS_MAX_BYTES", 8192)
        if not await _authenticate(websocket, api_token, max_bytes):
            return
        await websocket.send_json({"type": "ready", "session_id": session_id})
        while True:
            data = await _receive_message(websocket, max_bytes)
            if data is None:
                return
            msg_type = data.get("type")
            if msg_type == "interrupt":
                if speaking_task and not speaking_task.done():
                    speaking_task.cancel()
                await websocket.send_json({"type": "interrupted", "session_id": session_id})
            elif msg_type == "utterance":
                if speaking_task and not speaking_task.done():
                    speaking_task.cancel()
                text = data.get("text")
                text = text.strip() if isinstance(text, str) else ""
                if text:
                    speaking_task = asyncio.create_task(stream_reply(f"سمعتك يا بطل: {text}، كمل وياي."))
    except WebSocketDisconnect:
        pass
    finally:
        _active_connections -= 1
        if speaking_task and not speaking_task.done():
            speaking_task.cancel()
