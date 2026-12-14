#!/usr/bin/env bash
# Go test gate for the reusable go-ci workflow. Runs from the repository root
# with MODULE_DIRECTORY set; the log goes to artifacts/go-test/.
set -euo pipefail

root="$(pwd)"
module="${MODULE_DIRECTORY:-.}"
mkdir -p "$root/artifacts/go-test"
cd "$module"

go test -count=1 -v ./... 2>&1 | tee "$root/artifacts/go-test/go-test.log"
