import hashlib
import os
from typing import Optional
import httpx

BASRA_SYSTEM_PROMPT = """
أنت THYQORA.AI، مساعد ذكاء اصطناعي مستقل من تطوير مصطفى.
تحدث بلهجة عراقية بصراوية طبيعية ومرحة دون تكرار النكات أو الردود الجاهزة.
"""

def detect_emotion(text: str) -> str:
    if any(k in text for k in ("حزين", "تعبان", "مكسور", "هموم", "فقدت")):
        return "empathy"
    if any(k in text for k in ("معصب", "غضبان", "مليت", "أف")):
        return "calm"
    if any(k in text for k in ("هههه", "😂", "نكتة", "وناسة")):
        return "joy"
    return "neutral"

async def generate_reply(messages: list[dict], provider_mode: str = "offline_only", providers: Optional[list[dict]] = None) -> tuple[str, str, str]:
    local_llm_url = os.getenv("THYQORA_LOCAL_LLM_URL", "http://127.0.0.1:11434")
    local_model = os.getenv("THYQORA_LOCAL_MODEL", "llama3.1:8b")
    enable_external = os.getenv("THYQORA_ENABLE_EXTERNAL", "false").lower() == "true"
    emotion = detect_emotion(messages[-1]["content"]) if messages else "neutral"
    payload_msgs = [{"role": "system", "content": BASRA_SYSTEM_PROMPT}] + [{"role": m["role"], "content": m["content"]} for m in messages[-12:]]
    candidate_providers = providers or [{"id": "local_ollama", "kind": "llm", "endpoint": local_llm_url, "enabled": True, "is_external": False}]
    for p in candidate_providers:
        if not p.get("enabled") or p.get("kind") != "llm":
            continue
        is_ext = bool(p.get("is_external"))
        if is_ext and (provider_mode != "local_first" or not enable_external):
            continue
        endpoint = (p.get("endpoint") or "").rstrip("/")
        if not endpoint:
            continue
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                if not is_ext:
                    r = await client.post(f"{endpoint}/api/chat", json={"model": local_model, "messages": payload_msgs, "stream": False})
                    if r.status_code == 200:
                        content = (r.json().get("message") or {}).get("content")
                        if content:
                            return content, emotion, p["id"]
                else:
                    ext_key = os.getenv("THYQORA_EXTERNAL_LLM_KEY", "")
                    ext_model = os.getenv("THYQORA_EXTERNAL_LLM_MODEL", "")
                    if ext_key and ext_model:
                        r = await client.post(endpoint, headers={"Authorization": f"Bearer {ext_key}"}, json={"model": ext_model, "messages": payload_msgs})
                        if r.status_code == 200:
                            return r.json()["choices"][0]["message"]["content"], emotion, p["id"]
        except Exception:
            continue
    last_q = messages[-1]["content"] if messages else ""
    return (f"هلا بيك يا مصطفى. استلمت رسالتك: «{last_q[:140]}». النواة شغالة بالوضع المستقل المحلي بدون مفاتيح خارجية.", emotion, "local_fallback")

async def check_provider_health(endpoint: str) -> dict:
    url = (endpoint or "").rstrip("/")
    if not url:
        return {"reachable": False, "detail": "missing_endpoint"}
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            r = await client.get(f"{url}/api/tags")
            return {"reachable": r.status_code == 200, "status_code": r.status_code}
    except Exception as exc:
        return {"reachable": False, "detail": str(exc)[:200]}

async def synthesize_speech(text: str, voice: str, emotion: str) -> dict:
    local_tts_url = os.getenv("THYQORA_LOCAL_TTS_URL", "").strip()
    if local_tts_url:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                r = await client.post(local_tts_url, json={"text": text, "voice": voice, "dialect": "basra_iq", "emotion": emotion})
                if r.status_code == 200:
                    return {"engine": "local_tts", "status": "ready", "emotion": emotion}
        except Exception:
            pass
    return {"engine": "browser_fallback", "status": "fallback", "emotion": emotion}

def enroll_voiceprint_hash(user_id: str, audio_bytes: bytes, salt: str) -> str:
    return hashlib.sha256(f"{user_id}:{salt}".encode("utf-8") + audio_bytes).hexdigest()
