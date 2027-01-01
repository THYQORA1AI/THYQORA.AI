#!/bin/sh
set -eu

key_path=${THYQORA_KEYSTORE_PATH:-"$HOME/.config/thyqora/android/thyqora-release.keystore"}
key_alias=${THYQORA_KEY_ALIAS:-thyqora-release}
key_dir=$(dirname "$key_path")

if [ -e "$key_path" ]; then
  echo "Refusing to overwrite existing keystore: $key_path" >&2
  exit 1
fi

mkdir -p "$key_dir"
chmod 700 "$key_dir"
umask 077
keytool -genkeypair -v \
  -keystore "$key_path" \
  -alias "$key_alias" \
  -keyalg RSA \
  -keysize 4096 \
  -validity 10000
chmod 600 "$key_path"
printf 'Keystore created outside the repository: %s\n' "$key_path"
