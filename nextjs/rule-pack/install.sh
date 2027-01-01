#!/usr/bin/env bash
# Usage: install.sh <repo> [--skip-deps] [--no-baseline]
# Installs the Next.js rule pack into <repo>: copies the checks and ast-grep rules, adds the
# arch, slop and repo scripts, wires them into scripts/ci-local and writes the baseline of
# today's violations (ARCH-12: the baseline only shrinks).
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
if [[ $# -lt 1 || ${1:-} == -* ]]; then
  echo "Usage: install.sh <repo> [--skip-deps] [--no-baseline]" >&2
  exit 2
fi
if ! command -v node >/dev/null 2>&1; then
  echo "install needs Node 20 or newer. Fix: nvm use, or install Node." >&2
  exit 1
fi
if [[ $(node -p 'process.versions.node.split(".")[0]') -lt 20 ]]; then
  echo "install needs Node 20 or newer; you have $(node -v). Fix: nvm use." >&2
  exit 1
fi
if [[ ! -d $1 ]]; then
  echo "$1 is not a directory. Fix: pass the root of the repo." >&2
  exit 1
fi
node "$here/install.mjs" "$@"
