#!/usr/bin/env bash
# Upload Stambh3D to a Hugging Face Space: the full app (Docker) or the viewer alone (static).
#
#   deploy/huggingface/deploy.sh [owner/space] [--static] [--dry-run]
#
# Sign in once first with `hf auth login` (a token with write access).
#
# By default this uploads the full app for a Docker Space: the working tree as git sees it
# (committed and uncommitted files, minus anything .gitignore excludes), only the parts the image
# needs. Docker Spaces on CPU need a Hugging Face PRO subscription.
#
# --static builds the viewer and uploads only it, for a free Static Space: drawing, templates,
# 3D and the bundled results work; design runs, SAVE and DXF underlays need the full app.
#
# --dry-run lists the files without uploading.
set -euo pipefail

SPACE="vijaychandoliya/Stambh3D"
DRY=0
STATIC=0
for a in "$@"; do
  case "$a" in
    --dry-run) DRY=1 ;;
    --static) STATIC=1 ;;
    */*) SPACE="$a" ;;
    *) echo "usage: $0 [owner/space] [--static] [--dry-run]" >&2; exit 2 ;;
  esac
done

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
HF="${HF:-$ROOT/.venv/bin/hf}"
command -v "$HF" >/dev/null 2>&1 || HF=hf
cd "$ROOT"

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

if [ "$STATIC" = 1 ]; then
  (cd viewer && npm run build >/dev/null)
  cp -R viewer/dist/. "$STAGE/"
  cp deploy/huggingface/README.static.md "$STAGE/README.md"
else
  git ls-files -co --exclude-standard -- \
      engine/p2s engine/pyproject.toml \
      core/Cargo.toml core/Cargo.lock core/crates \
      viewer samples \
    | grep -v '/__pycache__/' \
    | tar -cf - -T - | tar -xf - -C "$STAGE"
  cp deploy/huggingface/Dockerfile "$STAGE/Dockerfile"
  cp deploy/huggingface/README.md "$STAGE/README.md"
  printf '%s\n' '**/node_modules' '**/dist' '**/target' '**/__pycache__' > "$STAGE/.dockerignore"
fi

N=$(find "$STAGE" -type f | wc -l | tr -d ' ')
SIZE=$(du -sh "$STAGE" | cut -f1)
MODE=$([ "$STATIC" = 1 ] && echo "static viewer" || echo "full app, Docker")
echo "Staged $N files ($SIZE, $MODE) for $SPACE"
if [ "$DRY" = 1 ]; then
  (cd "$STAGE" && find . -type f | sort)
  exit 0
fi

REV="$(git rev-parse --short HEAD)"
git diff --quiet HEAD -- . 2>/dev/null || REV="$REV + uncommitted changes"
"$HF" upload "$SPACE" "$STAGE" . --repo-type space --commit-message "Deploy Stambh3D, $MODE ($REV)"
echo "Uploaded. The Space rebuilds now: https://huggingface.co/spaces/$SPACE"
