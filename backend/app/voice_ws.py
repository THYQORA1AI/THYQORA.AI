import asyncio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

router = APIRouter()

@router.websocket("/ws/voice/{session_id}")
async def voice_stream(websocket: WebSocket, session_id: str):
    await websocket.accept()
    speaking_task: asyncio.Task | None = None
    async def stream_reply(text: str):
        chunks = [p.strip() for p in text.split("،") if p.strip()] or [text]
        for idx, chunk in enumerate(chunks):
            await websocket.send_json({"type": "audio_chunk", "index": idx, "text": chunk})
            await asyncio.sleep(0.05)
        await websocket.send_json({"type": "speaking_done"})
    try:
        while True:
            data = await websocket.receive_json()
            msg_type = data.get("type")
            if msg_type == "interrupt":
                if speaking_task and not speaking_task.done():
                    speaking_task.cancel()
                await websocket.send_json({"type": "interrupted", "session_id": session_id})
            elif msg_type == "utterance":
                if speaking_task and not speaking_task.done():
                    speaking_task.cancel()
                text = (data.get("text") or "").strip()
                if text:
                    speaking_task = asyncio.create_task(stream_reply(f"سمعتك يا بطل: {text}، كمل وياي."))
    except WebSocketDisconnect:
        if speaking_task and not speaking_task.done():
            speaking_task.cancel()
