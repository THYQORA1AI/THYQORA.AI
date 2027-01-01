import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { webcrypto } from "node:crypto";
import { TextEncoder } from "node:util";
import { runInNewContext } from "node:vm";

const html = readFileSync(new URL("../www/index.html", import.meta.url), "utf8");
const keyStart = html.indexOf("const OTA_PUBLIC_KEY_HEX = ");
const keyEnd = html.indexOf(";", keyStart) + 1;
const sourceStart = html.indexOf("function canonicalJson(value) {");
const sourceEnd = html.indexOf('document.getElementById("checkUpdateBtn").onclick', sourceStart);
assert.notEqual(keyStart, -1);
assert.notEqual(keyEnd, 0);
assert.notEqual(sourceStart, -1);
assert.notEqual(sourceEnd, -1);
const verifierSource = `${html.slice(keyStart, keyEnd)}\n${html.slice(sourceStart, sourceEnd)}`;
const manifest = JSON.parse(readFileSync(new URL("../../backend/updates/manifest.json", import.meta.url), "utf8"));

async function verify(candidate) {
  return runInNewContext(
    `(async () => { ${verifierSource}; return verifyOtaManifest(candidate); })()`,
    { candidate, crypto: webcrypto, atob, TextEncoder },
  );
}

test("browser verifier accepts the signed OTA manifest", async () => {
  assert.equal(await verify(manifest), true);
});

test("browser verifier rejects unsigned and modified manifests", async () => {
  const { signature, ...unsigned } = manifest;
  assert.equal(await verify(unsigned), false);
  assert.equal(await verify({ ...manifest, latest_version: "9.9.9" }), false);
});
