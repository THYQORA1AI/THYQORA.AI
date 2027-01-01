import json, os, re, subprocess, sys, tempfile, time
from pathlib import Path

DANGEROUS_PATTERNS = [
    r"\brm\s+-rf\b", r"\bsudo\b", r"\bmkfs\b", r"\bdd\s+if=",
    r"\bshutdown\b", r"\breboot\b", r"subprocess\.(Popen|run|call)",
    r"os\.system\s*\(", r"eval\s*\(", r"exec\s*\(",
]

def _projects_root() -> Path:
    p = Path(os.getenv("THYQORA_PROJECTS_DIR", "./data/projects")).resolve()
    p.mkdir(parents=True, exist_ok=True)
    return p

def check_command_safety(code_or_cmd: str) -> tuple[bool, list[str]]:
    hits = [p for p in DANGEROUS_PATTERNS if re.search(p, code_or_cmd, re.IGNORECASE)]
    return (len(hits) == 0, hits)

def save_project_version(project_id: str, filename: str, content: str) -> dict:
    safe_proj = re.sub(r"[^a-zA-Z0-9_-]", "_", project_id)
    safe_file = Path(filename).name
    proj_dir = (_projects_root() / safe_proj).resolve()
    if _projects_root() not in proj_dir.parents:
        raise ValueError("Invalid project path")
    versions_dir = proj_dir / "versions"
    versions_dir.mkdir(parents=True, exist_ok=True)
    (proj_dir / safe_file).write_text(content, encoding="utf-8")
    ts = int(time.time() * 1000)
    ver_path = versions_dir / f"{ts}_{safe_file}"
    ver_path.write_text(content, encoding="utf-8")
    meta_path = proj_dir / "manifest.json"
    manifest = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {"versions": []}
    manifest["versions"].append({"file": safe_file, "version_file": ver_path.name, "ts": ts})
    meta_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"project_id": safe_proj, "file": safe_file, "version": ver_path.name}

def run_python_isolated(code: str, approved_dangerous: bool = False, timeout_sec: int = 5) -> dict:
    safe, hits = check_command_safety(code)
    if not safe and not approved_dangerous:
        return {"status": "approval_required", "reason": "تم رصد أوامر أو استدعاءات حساسة؛ يلزم موافقة صريحة.", "patterns": hits}
    with tempfile.TemporaryDirectory(prefix="thyqora_sb_") as tmp:
        script = Path(tmp) / "main.py"
        script.write_text(code, encoding="utf-8")
        try:
            proc = subprocess.run([sys.executable, "-I", str(script)], cwd=tmp, capture_output=True, text=True, timeout=timeout_sec, env={"PATH": os.getenv("PATH", ""), "PYTHONNOUSERSITE": "1"})
            return {"status": "ok", "exit_code": proc.returncode, "stdout": proc.stdout[:4000], "stderr": proc.stderr[:4000]}
        except subprocess.TimeoutExpired:
            return {"status": "timeout", "error": f"تجاوز حد التنفيذ ({timeout_sec}s)"}
