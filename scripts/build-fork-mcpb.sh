#!/usr/bin/env bash
# Build the Chat read-only fork .mcpb from COMMITTED files only (KAN-46).
# Usage: scripts/build-fork-mcpb.sh [output-dir]   (default: ./dist-mcpb)
# Requires: git, node/npx (network on first run to fetch @anthropic-ai/mcpb), python3.
# Does not read or write any secrets; refuses to build from a dirty tree.
set -euo pipefail

MCPB_VERSION="${MCPB_VERSION:-2.1.2}"   # pinned CLI version of @anthropic-ai/mcpb
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="${1:-$REPO/dist-mcpb}"

cd "$REPO"
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "ERROR: tracked files have uncommitted changes; commit first." >&2
  exit 1
fi

VERSION="$(python3 -I -c 'import json;print(json.load(open("manifest.json"))["version"])')"
NAME="$(python3 -I -c 'import json;print(json.load(open("manifest.json"))["name"])')"
case "$VERSION" in *-fork.*) ;; *) echo "ERROR: manifest version '$VERSION' has no -fork.N suffix" >&2; exit 1;; esac

# Guard: the read-only Chat pinning must be present exactly once (env XOR --permissions).
python3 -I - <<'PY'
import json, sys
m = json.load(open("manifest.json"))
c = m["server"]["mcp_config"]
env, args = c["env"], c["args"]
assert env.get("WORKSPACE_MCP_TOOLS") == "chat", "WORKSPACE_MCP_TOOLS must be chat"
assert env.get("WORKSPACE_MCP_READ_ONLY") == "true", "WORKSPACE_MCP_READ_ONLY must be true"
assert env.get("WORKSPACE_MCP_DISABLED_TOOLS") == "download_chat_attachment", "download_chat_attachment must be disabled"
assert not any(k.startswith("GOOGLE_PSE") for k in env), "GOOGLE_PSE_* must not be in env"
assert not any(a.startswith("--permissions") or a in ("--read-only", "--tools") for a in args), \
    "do not combine CLI flags with the env pinning"
PY

SRC="$(mktemp -d)"
trap 'rm -rf "$SRC"' EXIT
git archive HEAD | tar -x -C "$SRC"          # tracked files only: no .venv, .git, caches

mkdir -p "$OUT_DIR"
OUT="$OUT_DIR/${NAME}-${VERSION}.mcpb"
rm -f "$OUT"
npx --yes "@anthropic-ai/mcpb@${MCPB_VERSION}" pack "$SRC" "$OUT"

# Post-checks on the produced archive (denylist; mcpb itself honours .mcpbignore).
LIST="$(python3 -I -c 'import sys,zipfile;print("\n".join(zipfile.ZipFile(sys.argv[1]).namelist()))' "$OUT")"
BAD="$(printf '%s\n' "$LIST" | grep -E '(^|/)(\.venv|\.git|tests|\.github|\.pytest_cache|__pycache__)(/|$)|(^|/)client_secret[^/]*\.json$|(^|/)\.env($|\.)|\.(pem|key|p12)$|token\.pickle|(^|/)credentials\.json$' || true)"
if [ -n "$BAD" ]; then echo "ERROR: forbidden files in archive:" >&2; echo "$BAD" >&2; exit 1; fi
printf '%s\n' "$LIST" | grep -qx 'manifest.json' || { echo "ERROR: manifest.json missing" >&2; exit 1; }

echo "OK: $OUT ($(wc -c < "$OUT" | tr -d ' ') bytes, $(printf '%s\n' "$LIST" | wc -l | tr -d ' ') files)"
shasum -a 256 "$OUT"
