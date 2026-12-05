#!/usr/bin/env bash
# One-time setup of the free toolchain. Safe to run again: it skips what is already there.
#
#   vdi-studio setup            (or: bash bin/setup.sh)
#
# Installs into runtime/ inside this repo (git-ignored):
#   venv/                      Python with numpy, Pillow, faster-whisper and VDI (the quality gate, github.com/ASV-Labs/vdi)
#   vdi/                       VDI source (pinned by VDI_REF, default main)
#   remotion-4.0.548/          one shared Remotion install; new projects link their node_modules here
# the Whisper small model into ${WHISPER_MODEL:-~/.cache/vdi-studio/whisper-small-ct2} (about 250 MB, for captions
# and the script check), and links bin/vdi-studio into ~/.local/bin.
#
# Needs: git, ffmpeg, tesseract, node 18+, python 3.10-3.13. macOS: brew install ffmpeg tesseract node python@3.12
# Debian/Ubuntu: sudo apt-get install ffmpeg tesseract-ocr nodejs npm python3-venv
# Env: SKIP_WHISPER=1 skips the model (the gate then skips its script check). VDI_REF=<tag|sha> pins VDI.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RT="$ROOT/runtime"; mkdir -p "$RT"
REMOTION_VER="4.0.548"
say() { printf '\n== %s\n' "$*"; }
missing=()
for t in git ffmpeg ffprobe tesseract node npm; do command -v "$t" >/dev/null || missing+=("$t"); done
if [ ${#missing[@]} -gt 0 ]; then
  if command -v brew >/dev/null; then
    say "installing with Homebrew: ${missing[*]}"
    pkgs=$(printf '%s\n' "${missing[@]}" | sed -e 's/ffprobe/ffmpeg/' -e 's/npm/node/' | sort -u | tr '\n' ' ')
    brew install $pkgs
  else
    echo "missing: ${missing[*]}. Install them (see the top of this file) and run this again." >&2; exit 2
  fi
fi

say "Python venv (numpy, Pillow, faster-whisper, VDI)"
# VDI needs Python 3.10+, and faster-whisper pins av<13, which has wheels only up to Python 3.13.
# On a Mac /usr/bin/python3 (3.9) often comes first on PATH and Homebrew's python3 may be newer than 3.13,
# so look for a 3.10-3.13 interpreter, and install python@3.12 with Homebrew if there is none.
okpy='import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,13) else 1)'
PY=""
for c in python3.12 python3.11 python3.13 python3.10 python3 /opt/homebrew/bin/python3.12 /usr/local/bin/python3.12; do
  p=$(command -v "$c" 2>/dev/null) || continue
  "$p" -c "$okpy" 2>/dev/null && { PY="$p"; break; }
done
if [ -z "$PY" ]; then
  if command -v brew >/dev/null; then say "installing python@3.12 with Homebrew"; brew install python@3.12; PY="$(brew --prefix)/bin/python3.12"
  else echo "need Python 3.10-3.13 and run this again." >&2; exit 2; fi
fi
echo "using $PY ($("$PY" --version))"
if [ -x "$RT/venv/bin/python3" ] && ! "$RT/venv/bin/python3" -c "$okpy"; then
  echo "existing venv uses an unsupported Python; rebuilding"; rm -rf "$RT/venv"
fi
[ -x "$RT/venv/bin/python3" ] || "$PY" -m venv "$RT/venv"
"$RT/venv/bin/pip" install -q --upgrade pip
"$RT/venv/bin/pip" install -q numpy Pillow
[ "${SKIP_WHISPER:-0}" = 1 ] || "$RT/venv/bin/pip" install -q faster-whisper
if [ ! -d "$RT/vdi/.git" ]; then git clone -q https://github.com/ASV-Labs/vdi "$RT/vdi"; fi
git -C "$RT/vdi" fetch -q origin "${VDI_REF:-main}" && git -C "$RT/vdi" checkout -q FETCH_HEAD
"$RT/venv/bin/pip" install -q -e "$RT/vdi"
"$RT/venv/bin/vdi" --version

say "Remotion $REMOTION_VER (shared by every project)"
R="$RT/remotion-$REMOTION_VER"; mkdir -p "$R"
cp "$ROOT/templates/motion-graphics/package.json" "$ROOT/templates/motion-graphics/package-lock.json" "$R/"
if [ ! -d "$R/node_modules/@remotion/cli" ]; then (cd "$R" && npm ci --no-audit --no-fund); else echo "already installed"; fi

M="${WHISPER_MODEL:-$HOME/.cache/vdi-studio/whisper-small-ct2}"
if [ "${SKIP_WHISPER:-0}" = 1 ]; then
  say "Whisper model skipped (SKIP_WHISPER=1)"
else
  say "Whisper small model (offline speech-to-text)"
  if [ -f "$M/model.bin" ]; then
    echo "already at $M"
  else
    mkdir -p "$M"
    if "$RT/venv/bin/python3" -c "from huggingface_hub import snapshot_download as d; d('Systran/faster-whisper-small', local_dir='$M')" 2>/dev/null \
       && [ -f "$M/model.bin" ]; then
      echo "downloaded Systran/faster-whisper-small from Hugging Face"
    elif [ "${WHISPER_NPM_MIRROR:-0}" = 1 ]; then
      # Opt-in fallback for networks that block Hugging Face: the same CTranslate2 int8 weights republished on npm
      # by a third party in 4 parts. Checked against the sha256 we pinned when we first used it.
      echo "Hugging Face unreachable; using the npm mirror (@skillninja/shortmovie-telop-model-p0..p3)"
      want="ca732cb1379efc49417d028465f543d83a39de2c61f3027678de103dc404ce73"
      tmp=$(mktemp -d)
      for i in 0 1 2 3; do (cd "$tmp" && npm pack -q "@skillninja/shortmovie-telop-model-p$i" >/dev/null && tar xzf ./*-p$i-*.tgz); done
      cat "$tmp"/package/model.bin.part{0,1,2,3} > "$M/model.bin"
      cp "$tmp"/package/{config.json,preprocessor_config.json,tokenizer.json,vocabulary.json} "$M/"
      got=$( (shasum -a 256 "$M/model.bin" 2>/dev/null || sha256sum "$M/model.bin") | awk '{print $1}')
      [ "$want" = "$got" ] || { echo "model checksum mismatch; deleting it" >&2; rm -f "$M/model.bin"; exit 1; }
      echo "model verified ($got)"
    else
      echo "could not reach Hugging Face. Either download Systran/faster-whisper-small into $M yourself," >&2
      echo "rerun with WHISPER_NPM_MIRROR=1 (third-party npm mirror, sha256-checked), or SKIP_WHISPER=1." >&2
      exit 1
    fi
  fi
fi

say "vdi-studio on your PATH"
mkdir -p "$HOME/.local/bin"
if [ "$(readlink "$HOME/.local/bin/vdi-studio" 2>/dev/null)" != "$ROOT/bin/vdi-studio" ]; then
  ln -sf "$ROOT/bin/vdi-studio" "$HOME/.local/bin/vdi-studio"
fi
echo "linked ~/.local/bin/vdi-studio -> $ROOT/bin/vdi-studio"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "add this to your shell profile: export PATH=\"\$HOME/.local/bin:\$PATH\"";; esac

say "done"
bash "$ROOT/bin/doctor.sh"
