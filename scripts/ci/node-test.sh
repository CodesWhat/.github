#!/usr/bin/env bash
# Node test gate for the reusable node-ci workflow. Runs from the repository
# root with MODULE_DIRECTORY set; the log goes to artifacts/node-test/.
set -euo pipefail

root="$(pwd)"
module="${MODULE_DIRECTORY:-.}"
mkdir -p "$root/artifacts/node-test"
cd "$module"

mkdir -p "$(npm config get cache)"
npm ci --ignore-scripts --no-audit --no-fund
node --test 2>&1 | tee "$root/artifacts/node-test/node-test.log"
