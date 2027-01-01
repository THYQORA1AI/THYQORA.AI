from datetime import datetime, timezone
from pathlib import Path
import json
import os

def _log_path() -> Path:
    p = Path(os.getenv("THYQORA_ERROR_LOG", "./data/errors.jsonl")).resolve()
    p.parent.mkdir(parents=True, exist_ok=True)
    return p

def record_error(source: str, detail: str, session_id: str | None = None) -> None:
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "source": source,
        "session_id": session_id,
        "detail": detail[:2000],
    }
    p = _log_path()
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
