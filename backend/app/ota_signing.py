import base64
import json

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

OTA_PUBLIC_KEY_HEX = "dc2505544dc4debe2bd2d517cc54cdf1577f2b1c78cb9adc47ecc610f635fa24"


def canonical_manifest_bytes(manifest: dict) -> bytes:
    unsigned_manifest = {key: value for key, value in manifest.items() if key != "signature"}
    return json.dumps(
        unsigned_manifest,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def verify_manifest_signature(manifest: dict, public_key_hex: str = OTA_PUBLIC_KEY_HEX) -> bool:
    if not isinstance(manifest, dict):
        return False
    signature = manifest.get("signature")
    if not isinstance(signature, str) or not signature:
        return False
    try:
        public_key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key_hex))
        public_key.verify(
            base64.b64decode(signature, validate=True),
            canonical_manifest_bytes(manifest),
        )
    except (InvalidSignature, TypeError, ValueError):
        return False
    return True
