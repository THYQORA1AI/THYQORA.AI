import hashlib
import json
from pathlib import Path

from fastapi.testclient import TestClient
from app.main import app
from app.sandbox import check_command_safety

client = TestClient(app)

def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

def test_blocks_dangerous_code():
    safe, hits = check_command_safety("import os; os.system('rm -rf /')")
    assert safe is False and len(hits) > 0

def test_safe_code_execution():
    r = client.post("/api/code/run", json={"code": "print(2 + 2)", "project_id": "demo"})
    assert r.status_code == 200
    assert r.json()["execution"]["stdout"].strip() == "4"

def test_dangerous_code_requires_explicit_approval():
    code = "eval(\"print('approved')\")"

    blocked = client.post("/api/code/run", json={"code": code})
    assert blocked.status_code == 200
    assert blocked.json()["execution"]["status"] == "approval_required"

    approved = client.post("/api/code/run", json={"code": code, "approved_dangerous": True})
    assert approved.status_code == 200
    assert approved.json()["execution"]["status"] == "ok"
    assert approved.json()["execution"]["stdout"].strip() == "approved"

def test_unapproved_code_is_not_saved_as_project_version(monkeypatch, tmp_path):
    monkeypatch.setenv("THYQORA_PROJECTS_DIR", str(tmp_path))
    response = client.post(
        "/api/code/run",
        json={"code": "eval('1 + 1')", "project_id": "approval-test"},
    )

    assert response.status_code == 200
    assert response.json()["execution"]["status"] == "approval_required"
    assert response.json()["version"] is None
    assert list(tmp_path.iterdir()) == []

def test_ota_manifest_matches_bundle_and_api():
    updates_dir = Path(__file__).resolve().parents[1] / "updates"
    manifest = json.loads((updates_dir / "manifest.json").read_text(encoding="utf-8"))
    bundle = (updates_dir / manifest["bundle_file"]).read_bytes()
    expected_hash = hashlib.sha256(bundle).hexdigest()

    assert expected_hash == manifest["sha256"]
    assert len(bundle) == manifest["size_bytes"]

    check = client.get("/api/updates/check?current_version=1.2.0")
    assert check.status_code == 200
    assert check.json()["update_available"] is True
    assert check.json()["sha256"] == expected_hash
    assert check.json()["size_bytes"] == len(bundle)

    response = client.get("/api/updates/bundle")
    assert response.status_code == 200
    assert hashlib.sha256(response.json()["html"].encode("utf-8")).hexdigest() == expected_hash
