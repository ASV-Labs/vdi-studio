#!/usr/bin/env bash
# Start a new video project from a template, ready for an agent to edit, render, gate, save and ship.
#
#   vdi-studio new <template> <slug> ["Title of the video"] [--example] [--no-v2]
#     template:  motion-graphics | talking-head
#     slug:      short-kebab-name (the folder becomes <workspace>/projects/YYYY-MM-DD_<slug>)
#     --example  talking-head only: copy in the synthetic example take, transcript and screen so it renders at once
#     --no-v2    skip `v2 init` (CI, or trying a template before installing v2; you can't save or ship without v2)
#
# Workspace: $VDI_STUDIO_WORKSPACE, or ./workspace inside this repo (git-ignored). Projects go in <workspace>/projects/,
# shipped files in <workspace>/finals/.
#
# What it does: makes the folder, runs `v2 init`, copies the template in, points v2's assemble at scripts/render.sh,
# fills in the title, starts brief.md, and links the shared Remotion install (runtime/remotion-<ver>, made once by
# setup.sh) so the project doesn't need its own ~375 MB node_modules.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
REMOTION_VER="4.0.548"
example=0; v2=1; pos=()
for a in "$@"; do
  case "$a" in
    --example) example=1 ;;
    --no-v2) v2=0 ;;
    -*) echo "unknown option: $a" >&2; exit 2 ;;
    *) pos+=("$a") ;;
  esac
done
tpl="${pos[0]:-}"; slug="${pos[1]:-}"; title="${pos[2]:-}"
if [ -z "$tpl" ] || [ -z "$slug" ] || [ ! -d "$ROOT/templates/$tpl" ]; then
  echo "usage: vdi-studio new <motion-graphics|talking-head> <slug> [\"Title\"] [--example] [--no-v2]" >&2; exit 2
fi
[[ "$slug" =~ ^[a-z0-9][a-z0-9-]*$ ]] || { echo "slug must be lowercase letters, digits and dashes: $slug" >&2; exit 2; }
[ -n "$title" ] || title="$slug"
WS="${VDI_STUDIO_WORKSPACE:-$ROOT/workspace}"
dest="$WS/projects/$(date +%F)_$slug"
[ -e "$dest" ] && { echo "already exists: $dest (pick another slug, or work in that project)" >&2; exit 1; }
if [ $v2 = 1 ] && ! command -v v2 >/dev/null; then
  echo "v2 not found on PATH. Install it (curl -fsSL https://v2.video/install.sh | sh, then add ~/.local/bin to PATH)," >&2
  echo "or pass --no-v2 to try the template without versioning." >&2; exit 2
fi

mkdir -p "$dest" "$WS/finals"
cd "$dest"
[ $v2 = 1 ] && v2 init >/dev/null
# template files (helper fragments are merged, not copied)
tar -C "$ROOT/templates/$tpl" --exclude=gitignore.add --exclude=v2ignore.add --exclude=v2-config.json --exclude=node_modules -cf - . | tar -xf -
cat "$ROOT/templates/$tpl/gitignore.add" >> .gitignore
if [ $v2 = 1 ]; then
  cat "$ROOT/templates/$tpl/v2ignore.add" >> .v2ignore
  cp "$ROOT/templates/$tpl/v2-config.json" .v2/config.json
fi
cp "$ROOT/templates/brief.md" brief.md.tpl

if [ $example = 1 ]; then
  ex="$ROOT/examples/$tpl"
  [ -d "$ex" ] || { echo "no example for $tpl (motion-graphics renders as is: its spec needs no media)" >&2; exit 2; }
  mkdir -p assets/imported src/data
  if [ $v2 = 1 ]; then
    v2 import "$ex/take.mp4" --as take.mp4 >/dev/null
    v2 import "$ex/screen-1.png" --as screen-1.png >/dev/null
  else
    cp "$ex/take.mp4" "$ex/screen-1.png" assets/imported/
  fi
  cp "$ex/words-raw.json" src/data/words-raw.json
  cp "$ex/vdi-accepted.txt" src/vdi-accepted.txt
fi

# title into the spec, README (v2.video shows its first line) and the brief
python3 - "$title" "$slug" "$tpl" "$(date +%F)" <<'EOF'
import json, sys
from pathlib import Path
title, slug, tpl, day = sys.argv[1:5]
p = Path("edit-spec.json"); s = json.loads(p.read_text()); s["title"] = title; p.write_text(json.dumps(s, indent=2) + "\n")
Path("README.md").write_text(f"# {title}\n\nA {tpl} video made with vdi-studio. The edit is `edit-spec.json`; "
                             f"`vdi-studio render` rebuilds it. See SPEC.md for every field.\n")
b = Path("brief.md.tpl").read_text()
b = b.replace("# <Title>", f"# {title}").replace("- **Slug:** \n", f"- **Slug:** {slug}\n").replace("- **Template:** \n", f"- **Template:** {tpl}\n")
Path("brief.md").write_text(b); Path("brief.md.tpl").unlink()
EOF

# project AGENTS.md: the vdi-studio rules first, v2's own block (written by v2 init) after
{ printf '# Agent rules for this project\n\n'
  printf 'Made with vdi-studio from the `%s` template. Playbook: `vdi-studio home` prints the install folder; read its docs/workflow.md.\n\n' "$tpl"
  printf '1. The edit is `edit-spec.json` (fields in SPEC.md). Change `src/Main.tsx` only for look and layout; never hard-code times or words there.\n'
  printf '2. Loop: edit the spec, `vdi-studio render`, `vdi-studio gate`, then `v2 save` with the gate result in `-m`.\n'
  printf '3. Read each gate FAIL as a to-do with a timestamp. Fix the cause; never game a check.\n'
  printf '4. Ship only a saved, gated version: `vdi-studio ship`. Never post, publish or push a link without the owner saying so.\n\n'
  [ -f AGENTS.md ] && cat AGENTS.md; } > AGENTS.md.new && mv AGENTS.md.new AGENTS.md

# Remotion: link the shared install when it exists, otherwise tell the agent how to install
RT="$ROOT/runtime/remotion-$REMOTION_VER/node_modules"
if [ -d "$RT" ]; then
  ln -s "$RT" node_modules
  echo "node_modules -> shared Remotion $REMOTION_VER install"
else
  echo "note: no shared Remotion install yet. Run 'vdi-studio setup' once, or 'npm ci' in this folder."
fi
echo "created $dest"
if [ $example = 1 ]; then
  echo "next: cd \"$dest\" && vdi-studio render && vdi-studio gate"
elif [ "$tpl" = talking-head ]; then
  echo "next: v2 import <take>, vdi-studio transcribe assets/imported/<take> src/data/words-raw.json, write the beats, vdi-studio render"
else
  echo "next: edit edit-spec.json, then vdi-studio render"
fi
