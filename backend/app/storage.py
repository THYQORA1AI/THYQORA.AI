import os
import sqlite3
import uuid
from pathlib import Path
from typing import Optional

def _db_path() -> Path:
    p = Path(os.getenv("THYQORA_DB_PATH", "./data/thyqora.db")).resolve()
    p.parent.mkdir(parents=True, exist_ok=True)
    return p

def _cipher():
    key = os.getenv("THYQORA_FERNET_KEY", "").strip()
    if not key:
        return None
    try:
        from cryptography.fernet import Fernet
        return Fernet(key.encode("utf-8"))
    except Exception:
        return None

def init_db() -> None:
    with sqlite3.connect(_db_path()) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                intent TEXT NOT NULL,
                emotion TEXT DEFAULT 'neutral',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS voice_prefs (
                user_id TEXT PRIMARY KEY,
                voice TEXT NOT NULL,
                dialect TEXT NOT NULL,
                emotion_sync INTEGER NOT NULL,
                voiceprint_hash_enc TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS providers (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                kind TEXT NOT NULL,
                endpoint TEXT NOT NULL,
                priority INTEGER NOT NULL DEFAULT 100,
                enabled INTEGER NOT NULL DEFAULT 1,
                is_external INTEGER NOT NULL DEFAULT 0
            )
        """)
        cols = [row[1] for row in conn.execute("PRAGMA table_info(voice_prefs)").fetchall()]
        if "voiceprint_hash_enc" not in cols:
            conn.execute("ALTER TABLE voice_prefs ADD COLUMN voiceprint_hash_enc TEXT")
        conn.execute("""
            INSERT OR IGNORE INTO providers (id, name, kind, endpoint, priority, enabled, is_external)
            VALUES ('local_ollama', 'Ollama Local', 'llm', ?, 1, 1, 0)
        """, (os.getenv("THYQORA_LOCAL_LLM_URL", "http://127.0.0.1:11434"),))
        conn.commit()

def append_message(session_id: str, role: str, content: str, intent: str, emotion: str = "neutral") -> str:
    init_db()
    msg_id = str(uuid.uuid4())
    with sqlite3.connect(_db_path()) as conn:
        conn.execute(
            "INSERT INTO messages (id, session_id, role, content, intent, emotion) VALUES (?, ?, ?, ?, ?, ?)",
            (msg_id, session_id, role, content, intent, emotion),
        )
        conn.commit()
    return msg_id

def get_messages(session_id: str) -> list[dict]:
    init_db()
    with sqlite3.connect(_db_path()) as conn:
        rows = conn.execute(
            "SELECT role, content, intent, emotion FROM messages WHERE session_id = ? ORDER BY rowid ASC",
            (session_id,),
        ).fetchall()
    return [{"role": r[0], "content": r[1], "intent": r[2], "emotion": r[3]} for r in rows]

def list_sessions() -> list[dict]:
    init_db()
    with sqlite3.connect(_db_path()) as conn:
        rows = conn.execute("""
            SELECT session_id, COUNT(*) as msg_count, MAX(rowid) as last_row
            FROM messages
            GROUP BY session_id
            ORDER BY last_row DESC
        """).fetchall()
    return [{"session_id": r[0], "messages_count": r[1]} for r in rows]

def delete_session(session_id: str) -> None:
    init_db()
    with sqlite3.connect(_db_path()) as conn:
        conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
        conn.commit()

def save_voice_pref(user_id: str, voice: str, emotion_sync: bool, vp_hash: Optional[str] = None) -> dict:
    init_db()
    cipher = _cipher()
    enc_hash = None
    if vp_hash:
        enc_hash = cipher.encrypt(vp_hash.encode("utf-8")).decode("utf-8") if cipher else vp_hash
    with sqlite3.connect(_db_path()) as conn:
        conn.execute("""
            INSERT INTO voice_prefs (user_id, voice, dialect, emotion_sync, voiceprint_hash_enc)
            VALUES (?, ?, 'basra_iq', ?, COALESCE(?, NULL))
            ON CONFLICT(user_id) DO UPDATE SET
                voice = excluded.voice,
                emotion_sync = excluded.emotion_sync,
                voiceprint_hash_enc = COALESCE(excluded.voiceprint_hash_enc, voice_prefs.voiceprint_hash_enc)
        """, (user_id, voice, 1 if emotion_sync else 0, enc_hash))
        conn.commit()
    return {
        "user_id": user_id, "voice": voice, "dialect": "basra_iq",
        "emotion_sync": emotion_sync, "encrypted": bool(cipher and vp_hash), "voiceprint_enrolled": bool(vp_hash),
    }

def upsert_provider(pid: str, name: str, kind: str, endpoint: str, priority: int, enabled: bool, is_external: bool) -> dict:
    init_db()
    with sqlite3.connect(_db_path()) as conn:
        conn.execute("""
            INSERT INTO providers (id, name, kind, endpoint, priority, enabled, is_external)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name, kind = excluded.kind, endpoint = excluded.endpoint,
                priority = excluded.priority, enabled = excluded.enabled, is_external = excluded.is_external
        """, (pid, name, kind, endpoint, priority, 1 if enabled else 0, 1 if is_external else 0))
        conn.commit()
    return {"id": pid, "name": name, "kind": kind, "endpoint": endpoint, "priority": priority, "enabled": enabled, "is_external": is_external}

def list_providers() -> list[dict]:
    init_db()
    with sqlite3.connect(_db_path()) as conn:
        rows = conn.execute("SELECT id, name, kind, endpoint, priority, enabled, is_external FROM providers ORDER BY priority ASC, id ASC").fetchall()
    return [{"id": r[0], "name": r[1], "kind": r[2], "endpoint": r[3], "priority": r[4], "enabled": bool(r[5]), "is_external": bool(r[6])} for r in rows]

def set_provider_enabled(pid: str, enabled: bool) -> bool:
    init_db()
    with sqlite3.connect(_db_path()) as conn:
        cur = conn.execute("UPDATE providers SET enabled = ? WHERE id = ?", (1 if enabled else 0, pid))
        conn.commit()
        return cur.rowcount > 0
