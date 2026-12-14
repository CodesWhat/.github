#!/usr/bin/env bash
# Go lint gate for the reusable go-ci workflow. Runs from the repository root
# with MODULE_DIRECTORY set to the module to check.
set -euo pipefail

module="${MODULE_DIRECTORY:-.}"
cd "$module"

go vet ./...
unformatted="$(gofmt -l .)"
if [ -n "$unformatted" ]; then
  echo "gofmt needs to run on:" >&2
  echo "$unformatted" >&2
  exit 1
fi
