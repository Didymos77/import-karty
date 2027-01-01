#!/bin/bash
# vytvor-podpis.sh: creates a stable LOCAL code signing identity for building Import karty.
#
# Why: an ad hoc signature (codesign -s -) has a different hash after every build, so macOS
# treats each new build as a new app and asks again for access to removable volumes (the card).
# With a self-signed identity the signing requirement is "identifier + this certificate",
# the same for every build, and the permission you gave once stays valid.
#
# What it does: openssl makes a self-signed certificate usable only for code signing
# (10 years), `security import` puts it with its private key into your login keychain and
# allows only /usr/bin/codesign to use the key. Nothing leaves your Mac. The certificate is not
# trusted by anyone else and is not an Apple Developer ID: it is good for this Mac only.
# Remove it any time in Keychain Access (login > My Certificates).
#
# Usage: app/vytvor-podpis.sh [--klicenka PATH]      (default: login keychain)
# Name: "Import karty local signing", or $IMPORT_KARTY_PODPIS (build.sh reads the same variable).
set -euo pipefail
NAME="${IMPORT_KARTY_PODPIS:-Import karty local signing}"
KC=""
[ "${1:-}" = "--klicenka" ] && KC="${2:?cesta ke klíčence}"
OPENSSL="$(command -v openssl || true)"
[ -n "$OPENSSL" ] || { echo "Chybí openssl."; exit 1; }

if security find-identity -p codesigning ${KC:+"$KC"} 2>/dev/null | grep -qF "\"$NAME\""; then
  echo "Identita „${NAME}“ už v klíčence je, nic nedělám."
  exit 0
fi
T="$(mktemp -d "${TMPDIR:-/tmp}/import-karty-podpis.XXXX")"
trap 'rm -rf "$T"' EXIT   # jen naše dočasná složka (klíč se smaže hned po importu)
HESLO="$("$OPENSSL" rand -hex 16)"
"$OPENSSL" req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=$NAME" \
  -keyout "$T/key.pem" -out "$T/cert.pem" \
  -addext "basicConstraints=critical,CA:false" \
  -addext "keyUsage=critical,digitalSignature" \
  -addext "extendedKeyUsage=critical,codeSigning" 2>/dev/null
# macOS `security` čte jen starší šifrování PKCS#12; OpenSSL 3+ ho dává přes -legacy
"$OPENSSL" pkcs12 -export -legacy -inkey "$T/key.pem" -in "$T/cert.pem" -name "$NAME" \
  -out "$T/id.p12" -passout "pass:$HESLO" 2>/dev/null \
  || "$OPENSSL" pkcs12 -export -inkey "$T/key.pem" -in "$T/cert.pem" -name "$NAME" \
       -out "$T/id.p12" -passout "pass:$HESLO"
security import "$T/id.p12" ${KC:+-k "$KC"} -P "$HESLO" -T /usr/bin/codesign >/dev/null
# zpětné ověření: identita je vidět pro codesign
if security find-identity -p codesigning ${KC:+"$KC"} | grep -qF "\"$NAME\""; then
  echo "OK: identita „${NAME}“ založena. Teď postav aplikaci: app/build.sh"
  echo "    macOS se u první karty po tomto buildu zeptá ještě jednou, pak už ne."
else
  echo "Identita se nezaložila (security find-identity ji nevidí)."
  exit 1
fi
