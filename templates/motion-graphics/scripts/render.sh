#!/usr/bin/env bash
# Render every format in edit-spec.json. This is the project's v2 "assemble" command.
#   1. python3 scripts/build.py   -> assets/generated/* and src/timeline.json (all timing and audio)
#   2. remotion render Main-<fmt> -> out/final-<fmt>.mp4 for each format
#   3. the first format is also copied to out/final.mp4, the file v2 saves and shows in `v2 diff`
# Options: FORMATS="9x16" bash scripts/render.sh   render a subset
#          FRAMES=0-89 bash scripts/render.sh       quick partial check (not for saving)
set -euo pipefail
cd "$(dirname "$0")/.."
[ -d node_modules ] || { echo "node_modules missing: run 'vdi-studio setup' once (then re-create the project), or 'npm ci' in $(pwd)" >&2; exit 2; }
# Python with numpy: the one vdi-studio set up (runtime/venv), else whatever python3 is on PATH
PY="${VDI_STUDIO_PY:-}"
[ -z "$PY" ] && command -v vdi-studio >/dev/null && PY="$(vdi-studio python)"
PY="${PY:-python3}"
"$PY" scripts/build.py
FMTS=${FORMATS:-$("$PY" -c "import json;print(' '.join(json.load(open('src/timeline.json'))['formats']))")}
mkdir -p out
first=""
for f in $FMTS; do
  extra=()
  [ -n "${FRAMES:-}" ] && extra+=(--frames="$FRAMES")
  [ -n "${REMOTION_BROWSER:-}" ] && extra+=(--browser-executable="$REMOTION_BROWSER")
  npx remotion render "Main-$f" "out/final-$f.mp4" --audio-bitrate=192k --log=warn ${extra[@]+"${extra[@]}"}
  [ -z "$first" ] && first=$f
done
cp "out/final-$first.mp4" out/final.mp4
echo "rendered: $(ls out/final-*.mp4 | tr '\n' ' ')(out/final.mp4 = $first)"
