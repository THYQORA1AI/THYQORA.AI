import hashlib, hmac, json, os, re, time, uuid
from collections import defaultdict, deque
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException, UploadFile, File, Header, Form, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.providers import generate_reply, synthesize_speech, enroll_voiceprint_hash, check_provider_health
from app.sandbox import run_python_isolated, save_project_version
from app.storage import init_db, append_message, get_messages, list_sessions, delete_session, save_voice_pref, upsert_provider, list_providers, set_provider_enabled
from app.voice_ws import router as voice_router
from app.error_log import record_error
from app.ota_signing import verify_manifest_signature

APP_NAME = "THYQORA.AI"
OWNER = "مصطفى"
APP_VERSION = os.getenv("THYQORA_APP_VERSION", "1.2.0")

app = FastAPI(title=f"{APP_NAME} Core", version=APP_VERSION)
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("THYQORA_ALLOWED_ORIGINS", "https://localhost,capacitor://localhost,http://localhost:8000,http://127.0.0.1:8000").split(","), allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.include_router(voice_router)
init_db()

_rate_buckets: dict[str, deque[float]] = defaultdict(deque)

class ChatRequest(BaseModel):
    session_id: Optional[str] = None
    message: str = Field(..., min_length=1, max_length=16000)
    mode: Literal["auto", "chat", "code", "media"] = "auto"
    provider_mode: Literal["local_first", "offline_only"] = "offline_only"
    voice: Literal["male_basra", "female_basra"] = "male_basra"

class CodeExecRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=32000)
    approved_dangerous: bool = False
    project_id: Optional[str] = None
    filename: str = "main.py"

class ProviderRequest(BaseModel):
    id: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=2, max_length=120)
    kind: Literal["llm", "stt", "tts", "vision"] = "llm"
    endpoint: str = Field(..., min_length=5, max_length=300)
    priority: int = Field(100, ge=1, le=999)
    enabled: bool = True
    is_external: bool = False

class ProviderToggleRequest(BaseModel):
    enabled: bool

def _env_flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() == "true"

def verify_access(x_thyqora_key: Optional[str], request: Optional[Request] = None, require_token: bool = False) -> None:
    api_token = os.getenv("THYQORA_API_TOKEN", "").strip()
    # Fail closed: anonymous access is an explicit local-development opt-in and never covers require_token routes.
    if not api_token and (require_token or not _env_flag("THYQORA_ALLOW_ANONYMOUS")):
        raise HTTPException(status_code=503, detail="المصادقة غير مهيأة على الخادم")
    if api_token and not hmac.compare_digest((x_thyqora_key or "").encode("utf-8"), api_token.encode("utf-8")):
        record_error("auth", "unauthorized_access_attempt")
        raise HTTPException(status_code=401, detail="غير مصرح بالوصول")
    limit = int(os.getenv("THYQORA_RATE_LIMIT_PER_MIN", "60"))
    client_ip = request.client.host if (request and request.client) else "local"
    now = time.time()
    q = _rate_buckets[client_ip]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(status_code=429, detail="تجاوز الحد المسموح للطلبات")
    q.append(now)

def _uploads_dir() -> Path:
    p = Path(os.getenv("THYQORA_UPLOADS_DIR", "./data/uploads")).resolve()
    p.mkdir(parents=True, exist_ok=True)
    return p

def _updates_dir() -> Path:
    env_dir = os.getenv("THYQORA_UPDATES_DIR", "").strip()
    candidates = [Path(env_dir)] if env_dir else []
    candidates += [Path(__file__).resolve().parent.parent / "updates", Path("../updates")]
    for c in candidates:
        rc = c.resolve()
        if rc.exists():
            return rc
    rc = (Path(__file__).resolve().parent.parent / "updates").resolve()
    rc.mkdir(parents=True, exist_ok=True)
    return rc

def _parse_version(v: str) -> tuple[int, ...]:
    parts = [int(x) for x in re.findall(r"\d+", v or "0")]
    return tuple(parts) if parts else (0,)

def _read_signed_update() -> tuple[dict, bytes]:
    manifest_path = _updates_dir() / "manifest.json"
    if not manifest_path.exists():
        raise HTTPException(status_code=404, detail="لا يوجد تحديث متاح")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=503, detail="ملف تحديث غير صالح") from exc
    if not isinstance(manifest, dict) or not verify_manifest_signature(manifest):
        raise HTTPException(status_code=503, detail="توقيع تحديث OTA غير صالح")
    bundle_file = Path(str(manifest.get("bundle_file", ""))).name
    bundle_path = (_updates_dir() / bundle_file).resolve()
    if not bundle_file or _updates_dir() not in bundle_path.parents or not bundle_path.is_file():
        raise HTTPException(status_code=503, detail="ملف التحديث غير موجود")
    try:
        content = bundle_path.read_bytes()
        expected_size = manifest["size_bytes"]
        expected_hash = manifest["sha256"]
    except (OSError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=503, detail="بيانات التحديث غير مكتملة") from exc
    if (
        not isinstance(expected_size, int)
        or expected_size != len(content)
        or not isinstance(expected_hash, str)
        or not hmac.compare_digest(hashlib.sha256(content).hexdigest(), expected_hash)
    ):
        raise HTTPException(status_code=503, detail="فشل التحقق من سلامة حزمة التحديث")
    return manifest, content

@app.get("/health")
def health():
    return {"app": APP_NAME, "owner": OWNER, "version": APP_VERSION, "status": "ok", "external_providers_required": False, "default_provider_mode": "offline_only"}

@app.get("/api/updates/check")
def check_updates(current_version: str = "1.0.0", channel: str = "beta"):
    manifest_path = _updates_dir() / "manifest.json"
    if not manifest_path.exists():
        return {"update_available": False, "current_version": current_version, "latest_version": APP_VERSION, "channel": channel}
    manifest, _ = _read_signed_update()
    latest = manifest.get("latest_version", current_version)
    return {"update_available": _parse_version(latest) > _parse_version(current_version), "current_version": current_version, "latest_version": latest, "channel": manifest.get("channel", channel), "notes": manifest.get("notes", ""), "bundle_url": manifest.get("bundle_url", "/api/updates/bundle"), "sha256": manifest["sha256"], "size_bytes": manifest["size_bytes"], "manifest": manifest}

@app.get("/api/updates/bundle")
def get_update_bundle():
    manifest, content = _read_signed_update()
    return {"version": manifest.get("latest_version", APP_VERSION), "notes": manifest.get("notes", ""), "sha256": hashlib.sha256(content).hexdigest(), "size_bytes": len(content), "html": content.decode("utf-8")}

@app.post("/api/chat")
async def chat(req: ChatRequest, request: Request, x_thyqora_key: Optional[str] = Header(default=None)):
    verify_access(x_thyqora_key, request)
    session_id = req.session_id or str(uuid.uuid4())
    intent = "code" if req.mode == "auto" and any(k in req.message.lower() for k in ("def ", "class ", "```", "كود", "خطأ")) else req.mode
    append_message(session_id, "user", req.message, intent)
    history = get_messages(session_id)
    reply, emotion, used_provider = await generate_reply(history, provider_mode=req.provider_mode, providers=list_providers())
    append_message(session_id, "assistant", reply, intent, emotion=emotion)
    tts_meta = await synthesize_speech(reply, req.voice, emotion)
    return {"session_id": session_id, "intent": intent, "emotion": emotion, "provider_used": used_provider, "reply": reply, "tts": tts_meta}

@app.get("/api/sessions")
def sessions_index(request: Request, x_thyqora_key: Optional[str] = Header(default=None)):
    verify_access(x_thyqora_key, request)
    return {"sessions": list_sessions()}

@app.get("/api/sessions/{session_id}")
def session_history(session_id: str, request: Request, x_thyqora_key: Optional[str] = Header(default=None)):
    verify_access(x_thyqora_key, request)
    return {"session_id": session_id, "messages": get_messages(session_id)}

@app.delete("/api/sessions/{session_id}")
def session_remove(session_id: str, request: Request, x_thyqora_key: Optional[str] = Header(default=None)):
    verify_access(x_thyqora_key, request)
    delete_session(session_id)
    return {"status": "deleted", "session_id": session_id}

@app.post("/api/code/run")
def code_run(req: CodeExecRequest, request: Request, x_thyqora_key: Optional[str] = Header(default=None)):
    verify_access(x_thyqora_key, request, require_token=True)
    if not _env_flag("THYQORA_ENABLE_CODE_EXEC"):
        raise HTTPException(status_code=403, detail="تنفيذ الكود معطل على هذا الخادم")
    result = run_python_isolated(req.code, approved_dangerous=req.approved_dangerous)
    if result["status"] == "approval_required":
        return {"version": None, "execution": result}
    version_info = save_project_version(req.project_id, req.filename, req.code) if req.project_id else None
    return {"version": version_info, "execution": result}

@app.post("/api/voice/enroll")
async def voice_enroll(user_id: str = Form("default"), voice: Literal["male_basra", "female_basra"] = Form("male_basra"), consent: bool = Form(...), audio: UploadFile = File(...), request: Request = None, x_thyqora_key: Optional[str] = Header(default=None)):
    verify_access(x_thyqora_key, request)
    if not consent:
        raise HTTPException(status_code=400, detail="يلزم موافقة المستخدم الصريحة لحفظ البصمة الصوتية")
    salt = os.getenv("THYQORA_VP_SALT", "change-me-in-env")
    vp_hash = enroll_voiceprint_hash(user_id, await audio.read(), salt)
    return save_voice_pref(user_id, voice, True, vp_hash=vp_hash)

@app.post("/api/files/inspect")
async def inspect_file(file: UploadFile = File(...), save_file: bool = Form(False), request: Request = None, x_thyqora_key: Optional[str] = Header(default=None)):
    verify_access(x_thyqora_key, request)
    max_bytes = int(os.getenv("THYQORA_MAX_UPLOAD_MB", "15")) * 1024 * 1024
    data = await file.read()
    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail="حجم الملف يتجاوز الحد المسموح")
    safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", Path(file.filename or "upload.bin").name)
    saved_path = None
    if save_file:
        target = (_uploads_dir() / f"{uuid.uuid4().hex[:8]}_{safe_name}").resolve()
        if _uploads_dir() not in target.parents:
            raise HTTPException(status_code=400, detail="مسار غير صالح")
        target.write_bytes(data)
        saved_path = str(target.name)
    preview = ""
    if (file.content_type or "").startswith("text/") or safe_name.endswith((".py", ".js", ".ts", ".json", ".md", ".txt", ".csv")):
        preview = data.decode("utf-8", errors="replace")[:1500]
    return {"filename": safe_name, "saved_as": saved_path, "size_kb": round(len(data) / 1024, 2), "text_preview": preview}

@app.get("/api/providers")
def providers_list(request: Request, x_thyqora_key: Optional[str] = Header(default=None)):
    verify_access(x_thyqora_key, request, require_token=True)
    return {"providers": list_providers()}

@app.post("/api/providers")
def providers_upsert(req: ProviderRequest, request: Request, x_thyqora_key: Optional[str] = Header(default=None)):
    verify_access(x_thyqora_key, request, require_token=True)
    return upsert_provider(req.id, req.name, req.kind, req.endpoint, req.priority, req.enabled, req.is_external)

@app.patch("/api/providers/{provider_id}")
def providers_toggle(provider_id: str, req: ProviderToggleRequest, request: Request, x_thyqora_key: Optional[str] = Header(default=None)):
    verify_access(x_thyqora_key, request, require_token=True)
    ok = set_provider_enabled(provider_id, req.enabled)
    if not ok:
        raise HTTPException(status_code=404, detail="المزود غير موجود")
    return {"id": provider_id, "enabled": req.enabled}

@app.get("/api/providers/{provider_id}/health")
async def providers_health(provider_id: str, request: Request, x_thyqora_key: Optional[str] = Header(default=None)):
    verify_access(x_thyqora_key, request, require_token=True)
    matched = next((p for p in list_providers() if p["id"] == provider_id), None)
    if not matched:
        raise HTTPException(status_code=404, detail="المزود غير موجود")
    return {"id": provider_id, "health": await check_provider_health(matched["endpoint"])}
