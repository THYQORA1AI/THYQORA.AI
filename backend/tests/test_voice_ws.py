import secrets
import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import voice_ws
from app.main import app

client = TestClient(app)
APP_ORIGIN = "https://localhost"


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch, tmp_path):
    for name in (
        "THYQORA_API_TOKEN", "THYQORA_ALLOW_ANONYMOUS", "THYQORA_ENABLE_VOICE_WS",
        "THYQORA_ALLOWED_ORIGINS", "THYQORA_VOICE_WS_MAX_BYTES",
        "THYQORA_VOICE_WS_MAX_CONNECTIONS", "THYQORA_VOICE_WS_AUTH_TIMEOUT", "THYQORA_LOCAL_TTS_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("THYQORA_DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("THYQORA_ERROR_LOG", str(tmp_path / "errors.jsonl"))
    monkeypatch.setenv("THYQORA_UPLOADS_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("THYQORA_LOCAL_LLM_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("THYQORA_RATE_LIMIT_PER_MIN", "1000000")


@pytest.fixture
def token(monkeypatch):
    value = secrets.token_hex(16)
    monkeypatch.setenv("THYQORA_API_TOKEN", value)
    return value


@pytest.fixture
def voice_enabled(monkeypatch, token):
    monkeypatch.setenv("THYQORA_ENABLE_VOICE_WS", "true")
    return token


def connect(origin=APP_ORIGIN):
    headers = {} if origin is None else {"origin": origin}
    return client.websocket_connect("/ws/voice/s1", headers=headers)


def authenticate(ws, token):
    ws.send_json({"type": "auth", "token": token})
    assert ws.receive_json() == {"type": "ready", "session_id": "s1"}


def close_code(ws):
    with pytest.raises(WebSocketDisconnect) as closed:
        ws.receive_json()
    return closed.value.code


def rejected_code(origin=APP_ORIGIN):
    with pytest.raises(WebSocketDisconnect) as rejected:
        with connect(origin):
            pass
    return rejected.value.code


def read_reply(ws):
    chunks = []
    while (message := ws.receive_json())["type"] == "audio_chunk":
        chunks.append(message["text"])
    assert message == {"type": "speaking_done"}
    return chunks


@pytest.mark.parametrize("value", [None, "false", "1"])
def test_voice_ws_is_disabled_unless_explicitly_enabled(monkeypatch, token, value):
    if value is not None:
        monkeypatch.setenv("THYQORA_ENABLE_VOICE_WS", value)
    assert rejected_code() == 1008


def test_voice_ws_needs_a_configured_token_even_with_anonymous_opt_in(monkeypatch):
    monkeypatch.setenv("THYQORA_ENABLE_VOICE_WS", "true")
    monkeypatch.setenv("THYQORA_ALLOW_ANONYMOUS", "true")
    assert rejected_code() == 1008


@pytest.mark.parametrize("origin", [None, "", "null", "https://attacker.invalid", "https://localhost.attacker.invalid"])
def test_voice_ws_rejects_untrusted_origin(voice_enabled, origin):
    assert rejected_code(origin) == 1008


def test_wildcard_never_allows_an_origin(monkeypatch, voice_enabled):
    monkeypatch.setenv("THYQORA_ALLOWED_ORIGINS", "*")
    assert rejected_code("*") == 1008
    assert rejected_code("https://attacker.invalid") == 1008


@pytest.mark.parametrize("message", [
    {"type": "auth", "token": "wrong"},
    {"type": "auth"},
    {"type": "auth", "token": 5},
    {"type": "utterance", "text": "hi"},
])
def test_voice_ws_rejects_bad_authentication(voice_enabled, message):
    with connect() as ws:
        ws.send_json(message)
        assert close_code(ws) == 1008


def test_token_in_url_does_not_authenticate(voice_enabled):
    with client.websocket_connect(f"/ws/voice/s1?token={voice_enabled}", headers={"origin": APP_ORIGIN}) as ws:
        ws.send_json({"type": "utterance", "text": "hi"})
        assert close_code(ws) == 1008


def test_voice_ws_authentication_times_out(monkeypatch, voice_enabled):
    monkeypatch.setenv("THYQORA_VOICE_WS_AUTH_TIMEOUT", "1")
    started = time.monotonic()
    with connect() as ws:
        assert close_code(ws) == 1008
    assert time.monotonic() - started >= 0.9


@pytest.mark.parametrize("authenticated", [False, True])
def test_voice_ws_rejects_oversized_message(voice_enabled, authenticated):
    with connect() as ws:
        if authenticated:
            authenticate(ws, voice_enabled)
        ws.send_text("ش" * 4097)  # 8194 bytes: the limit counts bytes, not characters
        assert close_code(ws) == 1009


@pytest.mark.parametrize("frame", ["not json", "[1]", '"text"'])
def test_voice_ws_rejects_malformed_message(voice_enabled, frame):
    with connect() as ws:
        authenticate(ws, voice_enabled)
        ws.send_text(frame)
        assert close_code(ws) == 1003


def test_voice_ws_rejects_binary_frame(voice_enabled):
    with connect() as ws:
        authenticate(ws, voice_enabled)
        ws.send_bytes(b"x")
        assert close_code(ws) == 1003


def test_voice_ws_limits_connections_and_releases_slots(monkeypatch, voice_enabled):
    monkeypatch.setenv("THYQORA_VOICE_WS_MAX_CONNECTIONS", "1")
    for _ in range(2):  # the second round proves the slot was released
        with connect() as ws:
            authenticate(ws, voice_enabled)
            assert rejected_code() == 1013
    with connect() as ws:
        ws.send_json({"type": "auth", "token": "wrong"})
        assert close_code(ws) == 1008
    with connect() as ws:
        authenticate(ws, voice_enabled)
    assert voice_ws._active_connections == 0


def test_voice_conversation_still_streams_and_interrupts(voice_enabled):
    with connect() as ws:
        authenticate(ws, voice_enabled)
        ws.send_json({"type": "utterance", "text": "شلونك"})
        assert read_reply(ws) == ["سمعتك يا بطل: شلونك", "كمل وياي."]

        ws.send_json({"type": "utterance", "text": "، ".join(["كلمة"] * 20)})
        assert ws.receive_json()["type"] == "audio_chunk"
        ws.send_json({"type": "interrupt"})
        while (message := ws.receive_json())["type"] == "audio_chunk":
            pass
        assert message == {"type": "interrupted", "session_id": "s1"}

        ws.send_json({"type": "utterance", "text": "بعدك وياي"})
        assert read_reply(ws)[0] == "سمعتك يا بطل: بعدك وياي"


@pytest.mark.parametrize("voice", ["male_basra", "female_basra"])
def test_text_and_speech_to_text_chat_work_with_voice_ws_disabled(token, voice):
    """The shipped UI sends both typed text and recognised speech to POST /api/chat."""
    headers = {"X-Thyqora-Key": token}
    response = client.post("/api/chat", json={"message": "هلا", "voice": voice}, headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["reply"]
    assert body["tts"] == {"engine": "browser_fallback", "status": "fallback", "emotion": body["emotion"]}
    history = client.get(f"/api/sessions/{body['session_id']}", headers=headers).json()["messages"]
    assert [m["role"] for m in history] == ["user", "assistant"]


@pytest.mark.parametrize("origin", ["https://localhost", "capacitor://localhost", "http://localhost:8000"])
def test_app_origins_can_still_preflight_chat(origin):
    response = client.options("/api/chat", headers={
        "origin": origin,
        "access-control-request-method": "POST",
        "access-control-request-headers": "content-type,x-thyqora-key",
    })
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
