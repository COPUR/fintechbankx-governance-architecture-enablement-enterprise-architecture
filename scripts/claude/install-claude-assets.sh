#!/usr/bin/env bash
# Install the FinTechBankX project skills (fbx-*), role agents and the domain guard hook into another
# repository's .claude/ directory, or into the user-level Claude directory.
#
#   scripts/claude/install-claude-assets.sh --project <repo-dir>   # <repo-dir>/.claude
#   scripts/claude/install-claude-assets.sh --user                 # $HOME/.claude
#   options: --dry-run  --uninstall
#            --force  also overwrite same-named files this script did not install
#                     (the old copy is kept as <file>.bak.<epoch>)
#
# Files are copied, not linked, so the target repository can commit them.
# A manifest (.claude/.fbx-assets) records what this script wrote; re-running
# upgrades those files in place, and --uninstall
# removes only those files. Works with macOS /bin/bash 3.2.
set -euo pipefail

SRC="$(cd "$(dirname "$0")/../../.claude" && pwd)"
TARGET=""; DRY=0; FORCE=0; UNINSTALL=0

usage() { sed -n '2,14p' "$0"; exit 2; }
while [ $# -gt 0 ]; do
  case "$1" in
    --project) [ $# -ge 2 ] || usage; TARGET="$(cd "$2" && pwd)/.claude"; shift 2 ;;
    --user) TARGET="$HOME/.claude"; shift ;;
    --dry-run) DRY=1; shift ;;
    --force) FORCE=1; shift ;;
    --uninstall) UNINSTALL=1; shift ;;
    -h|--help) usage ;;
    *) echo "unknown option: $1" >&2; usage ;;
  esac
done
[ -n "$TARGET" ] || usage
[ "$TARGET" != "$SRC" ] || { echo "target is the source repository; nothing to do" >&2; exit 0; }

MANIFEST="$TARGET/.fbx-assets"
run() { if [ "$DRY" -eq 1 ]; then echo "would: $*"; else "$@"; fi; }

if [ "$UNINSTALL" -eq 1 ]; then
  [ -f "$MANIFEST" ] || { echo "no manifest at $MANIFEST; nothing to remove"; exit 0; }
  while IFS= read -r rel; do
    [ -n "$rel" ] || continue
    run rm -f "$TARGET/$rel"
    run rmdir "$(dirname "$TARGET/$rel")" 2>/dev/null || true
  done < "$MANIFEST"
  run rm -f "$MANIFEST"
  echo "removed FinTechBankX assets from $TARGET"
  exit 0
fi

rc=0; written=""
install_file() {
  local rel="$1" src="$SRC/$1" dst="$TARGET/$1"
  if [ -f "$dst" ] && ! cmp -s "$src" "$dst"; then
    if ! grep -qxF "$rel" "$MANIFEST" 2>/dev/null && [ "$FORCE" -ne 1 ]; then
      echo "skip (exists, not installed by this script; use --force): $rel" >&2; rc=3; return
    fi
    [ "$FORCE" -eq 1 ] && run cp "$dst" "$dst.bak.$(date +%s)"
  fi
  run mkdir -p "$(dirname "$dst")"
  run cp "$src" "$dst"
  written="$written$rel
"
}

for f in "$SRC"/skills/fbx-*/SKILL.md; do install_file "skills/$(basename "$(dirname "$f")")/SKILL.md"; done
for f in "$SRC"/agents/*.md; do install_file "agents/$(basename "$f")"; done
install_file "hooks/fbx_domain_guard.py"
install_file "hooks/settings.snippet.json"

if [ "$DRY" -eq 0 ]; then
  mkdir -p "$TARGET"
  { [ -f "$MANIFEST" ] && cat "$MANIFEST"; printf '%s' "$written"; } | sort -u | sed '/^$/d' > "$MANIFEST.tmp"
  mv "$MANIFEST.tmp" "$MANIFEST"
fi
echo "installed into $TARGET (restart Claude Code to pick up new agents)"
echo "to turn on the domain guard hook, merge $TARGET/hooks/settings.snippet.json into $TARGET/settings.json (see .claude/hooks/README.md)"
exit $rc
