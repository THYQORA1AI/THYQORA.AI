import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import sys

from cryptography.hazmat.primitives import serialization

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ota_signing import OTA_PUBLIC_KEY_HEX, canonical_manifest_bytes

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
MANIFEST_PATHS = (
    REPOSITORY_ROOT / "backend/updates/manifest.json",
    REPOSITORY_ROOT / "updates/manifest.json",
)


def main() -> None:
    key_path = os.environ.get("THYQORA_OTA_PRIVATE_KEY")
    if not key_path:
        raise SystemExit("Set THYQORA_OTA_PRIVATE_KEY to the private key file outside this repository.")
    private_key = serialization.load_pem_private_key(Path(key_path).read_bytes(), password=None)
    if not hmac.compare_digest(
        private_key.public_key().public_bytes(
            serialization.Encoding.Raw,
            serialization.PublicFormat.Raw,
        ).hex(),
        OTA_PUBLIC_KEY_HEX,
    ):
        raise SystemExit("The OTA private key does not match the public key pinned in the app.")

    manifests = [json.loads(path.read_text(encoding="utf-8")) for path in MANIFEST_PATHS]
    for path, manifest in zip(MANIFEST_PATHS, manifests, strict=True):
        bundle_path = path.parent / Path(manifest["bundle_file"]).name
        bundle = bundle_path.read_bytes()
        if len(bundle) != manifest["size_bytes"] or not hmac.compare_digest(
            hashlib.sha256(bundle).hexdigest(),
            manifest["sha256"],
        ):
            raise SystemExit(f"Bundle integrity metadata does not match: {bundle_path}")
    if canonical_manifest_bytes(manifests[0]) != canonical_manifest_bytes(manifests[1]):
        raise SystemExit("Root and backend OTA manifests do not match.")

    signature = base64.b64encode(private_key.sign(canonical_manifest_bytes(manifests[0]))).decode("ascii")
    for path, manifest in zip(MANIFEST_PATHS, manifests, strict=True):
        manifest["signature"] = signature
        path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
