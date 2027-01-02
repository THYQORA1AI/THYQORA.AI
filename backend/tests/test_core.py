import base64
import hashlib
import json
import secrets
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from app.main import app
from app.ota_signing import canonical_manifest_bytes, verify_manifest_signature
from app.sandbox import check_command_safety

client = TestClient(app)

@pytest.fixture(autouse=True)
def isolated_security_env(monkeypatch):
    for name in ("THYQORA_API_TOKEN", "THYQORA_ALLOW_ANONYMOUS", "THYQORA_ENABLE_CODE_EXEC"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("THYQORA_RATE_LIMIT_PER_MIN", "1000000")

@pytest.fixture
def auth_headers(monkeypatch):
    token = secrets.token_hex(16)
    monkeypatch.setenv("THYQORA_API_TOKEN", token)
    return {"X-Thyqora-Key": token}

@pytest.fixture
def code_exec_headers(monkeypatch, auth_headers):
    monkeypatch.setenv("THYQORA_ENABLE_CODE_EXEC", "true")
    return auth_headers

def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

def test_blocks_dangerous_code():
    safe, hits = check_command_safety("import os; os.system('rm -rf /')")
    assert safe is False and len(hits) > 0

def test_safe_code_execution(code_exec_headers):
    r = client.post("/api/code/run", json={"code": "print(2 + 2)", "project_id": "demo"}, headers=code_exec_headers)
    assert r.status_code == 200
    assert r.json()["execution"]["stdout"].strip() == "4"

def test_dangerous_code_requires_explicit_approval(code_exec_headers):
    code = "eval(\"print('approved')\")"

    blocked = client.post("/api/code/run", json={"code": code}, headers=code_exec_headers)
    assert blocked.status_code == 200
    assert blocked.json()["execution"]["status"] == "approval_required"

    approved = client.post("/api/code/run", json={"code": code, "approved_dangerous": True}, headers=code_exec_headers)
    assert approved.status_code == 200
    assert approved.json()["execution"]["status"] == "ok"
    assert approved.json()["execution"]["stdout"].strip() == "approved"

def test_unapproved_code_is_not_saved_as_project_version(monkeypatch, tmp_path, code_exec_headers):
    monkeypatch.setenv("THYQORA_PROJECTS_DIR", str(tmp_path))
    response = client.post(
        "/api/code/run",
        json={"code": "eval('1 + 1')", "project_id": "approval-test"},
        headers=code_exec_headers,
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

CODE_BODY = {"code": "print(1)"}
PROVIDER_BODY = {"id": "probe", "name": "probe", "endpoint": "http://probe.invalid"}
PROVIDER_ROUTES = [
    ("GET", "/api/providers", {}),
    ("POST", "/api/providers", {"json": PROVIDER_BODY}),
    ("PATCH", "/api/providers/probe", {"json": {"enabled": False}}),
    ("GET", "/api/providers/probe/health", {}),
]
TOKEN_ONLY_ROUTES = PROVIDER_ROUTES + [("POST", "/api/code/run", {"json": CODE_BODY})]
PROTECTED_ROUTES = TOKEN_ONLY_ROUTES + [
    ("POST", "/api/chat", {"json": {"message": "hi"}}),
    ("GET", "/api/sessions", {}),
    ("GET", "/api/sessions/probe", {}),
    ("DELETE", "/api/sessions/probe", {}),
    ("POST", "/api/voice/enroll", {"data": {"consent": "true"}, "files": {"audio": ("a.wav", b"x")}}),
    ("POST", "/api/files/inspect", {"files": {"file": ("a.txt", b"x")}}),
]
PUBLIC_PATHS = {"/health", "/api/updates/check", "/api/updates/bundle"}

@pytest.mark.parametrize("method,path,kwargs", PROTECTED_ROUTES)
def test_protected_routes_fail_closed_without_configured_token(method, path, kwargs):
    assert client.request(method, path, **kwargs).status_code == 503

@pytest.mark.parametrize("method,path,kwargs", PROTECTED_ROUTES)
def test_protected_routes_reject_missing_or_wrong_token(auth_headers, method, path, kwargs):
    assert client.request(method, path, **kwargs).status_code == 401
    assert client.request(method, path, headers={"X-Thyqora-Key": "wrong"}, **kwargs).status_code == 401

@pytest.mark.parametrize("method,path,kwargs", TOKEN_ONLY_ROUTES)
def test_anonymous_opt_in_never_opens_code_or_providers(monkeypatch, method, path, kwargs):
    monkeypatch.setenv("THYQORA_ALLOW_ANONYMOUS", "true")
    monkeypatch.setenv("THYQORA_ENABLE_CODE_EXEC", "true")
    assert client.request(method, path, **kwargs).status_code == 503

def test_anonymous_opt_in_allows_other_routes(monkeypatch):
    monkeypatch.setenv("THYQORA_ALLOW_ANONYMOUS", "true")
    assert client.get("/api/sessions").status_code == 200

@pytest.mark.parametrize("value", [None, "", "false", "1", "yes"])
def test_code_execution_is_disabled_unless_explicitly_enabled(monkeypatch, auth_headers, value):
    if value is not None:
        monkeypatch.setenv("THYQORA_ENABLE_CODE_EXEC", value)
    monkeypatch.setattr("app.main.run_python_isolated", lambda *a, **k: pytest.fail("code was executed"))
    response = client.post("/api/code/run", json={**CODE_BODY, "approved_dangerous": True}, headers=auth_headers)
    assert response.status_code == 403

def test_every_api_route_is_classified():
    known = {path.replace("probe", "{}") for _, path, _ in PROTECTED_ROUTES}
    for path in app.openapi()["paths"]:
        if path not in PUBLIC_PATHS:
            assert path.replace("{session_id}", "{}").replace("{provider_id}", "{}") in known, path
