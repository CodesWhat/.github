#!/usr/bin/env bash
# Go fuzz gate for the reusable go-ci workflow. Runs from the repository root
# with MODULE_DIRECTORY, FUZZER and PKG set; the log goes to artifacts/go-fuzz/.
set -euo pipefail

: "${FUZZER:?FUZZER is required}"
: "${PKG:?PKG is required}"

root="$(pwd)"
module="${MODULE_DIRECTORY:-.}"
mkdir -p "$root/artifacts/go-fuzz"
cd "$module"

log="$root/artifacts/go-fuzz/${FUZZER}.log"

# go test -fuzz exits 0 when nothing matches, so a renamed target would pass.
# -list also prints ordinary tests, which -fuzz ignores.
if ! listed="$(go test -list "^${FUZZER}\$" "$PKG" 2>&1)"; then
  printf '%s\n' "$listed" | tee "$log"
  exit 1
fi
if [[ "$FUZZER" != Fuzz* ]] || ! grep -Fxq -- "$FUZZER" <<<"$listed"; then
  printf '%s\n' "$listed" "::error::no fuzz target named ${FUZZER} in package ${PKG}" | tee "$log"
  exit 1
fi

go test -run '^$' -fuzz "^${FUZZER}\$" -fuzztime 5s "$PKG" 2>&1 |
  tee "$log"
