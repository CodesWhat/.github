#!/usr/bin/env bash
# Node lint gate for the reusable node-ci workflow. Runs from the repository
# root with MODULE_DIRECTORY set to the module to check.
set -euo pipefail

module="${MODULE_DIRECTORY:-.}"
cd "$module"

mkdir -p "$(npm config get cache)"
npm ci --ignore-scripts --no-audit --no-fund
for file in ./*.js; do
  node --check "$file"
done
