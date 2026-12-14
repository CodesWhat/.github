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

go test -run '^$' -fuzz "^${FUZZER}\$" -fuzztime 5s "$PKG" 2>&1 |
  tee "$root/artifacts/go-fuzz/${FUZZER}.log"
