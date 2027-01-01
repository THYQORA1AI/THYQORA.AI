import os
from pathlib import Path

PROPERTIES_PATH = Path(__file__).resolve().parents[1] / "android/keystore.properties"
KEYSTORE_PATH = Path("/tmp/thyqora-signing/release.keystore")
SECRET_PROPERTIES = {
    "storePassword": "THYQORA_STORE_PASSWORD",
    "keyAlias": "THYQORA_KEY_ALIAS",
    "keyPassword": "THYQORA_KEY_PASSWORD",
}


def escape_property(value: str) -> str:
    escaped = []
    for character in value:
        codepoint = ord(character)
        if character == "\\":
            escaped.append("\\\\")
        elif character == " ":
            escaped.append("\\ ")
        elif character in "=:#!":
            escaped.append("\\" + character)
        elif character == "\t":
            escaped.append("\\t")
        elif character == "\f":
            escaped.append("\\f")
        elif codepoint < 0x20 or codepoint > 0x7E:
            encoded = character.encode("utf-16-be")
            escaped.extend(f"\\u{int.from_bytes(encoded[i:i + 2], 'big'):04x}" for i in range(0, len(encoded), 2))
        else:
            escaped.append(character)
    return "".join(escaped)


def main() -> None:
    properties = {"storeFile": str(KEYSTORE_PATH)}
    for property_name, env_name in SECRET_PROPERTIES.items():
        value = os.environ.get(env_name, "")
        if not value or "\n" in value or "\r" in value:
            raise SystemExit(f"Required signing secret is missing or invalid: {env_name}")
        properties[property_name] = value
    PROPERTIES_PATH.write_text(
        "".join(f"{key}={escape_property(value)}\n" for key, value in properties.items()),
        encoding="ascii",
    )
    PROPERTIES_PATH.chmod(0o600)
