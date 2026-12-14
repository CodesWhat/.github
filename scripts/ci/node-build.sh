#!/usr/bin/env bash
# Node build gate for the reusable node-ci workflow. Runs from the repository
# root with MODULE_DIRECTORY set; the build output goes to artifacts/node-build/.
set -euo pipefail

root="$(pwd)"
module="${MODULE_DIRECTORY:-.}"
mkdir -p "$root/artifacts/node-build"
cd "$module"

mkdir -p "$(npm config get cache)"
npm ci --ignore-scripts --no-audit --no-fund
npm run build
cp -R dist/. "$root/artifacts/node-build/"
