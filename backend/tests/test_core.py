import base64
import hashlib
import json
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from app.main import app
from app.ota_signing import canonical_manifest_bytes, verify_manifest_signature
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

    assert verify_manifest_signature(manifest)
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

def test_ed25519_ota_signature_detects_tampering_and_missing_signature():
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw,
    ).hex()
    manifest = {"latest_version": "1.2.2", "sha256": "abc", "size_bytes": 3}
    manifest["signature"] = base64.b64encode(
        private_key.sign(canonical_manifest_bytes(manifest))
    ).decode("ascii")

    assert verify_manifest_signature(manifest, public_key)
    assert not verify_manifest_signature({key: value for key, value in manifest.items() if key != "signature"}, public_key)
    tampered = {**manifest, "latest_version": "9.9.9"}
    assert not verify_manifest_signature(tampered, public_key)

def test_ota_endpoints_reject_unsigned_manifest(monkeypatch, tmp_path):
    bundle = b"<html>not signed</html>"
    (tmp_path / "index.html").write_bytes(bundle)
    manifest = {
        "latest_version": "9.9.9",
        "bundle_file": "index.html",
        "sha256": hashlib.sha256(bundle).hexdigest(),
        "size_bytes": len(bundle),
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr("app.main._updates_dir", lambda: tmp_path)

    assert client.get("/api/updates/check").status_code == 503
    assert client.get("/api/updates/bundle").status_code == 503
