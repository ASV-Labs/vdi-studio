#!/usr/bin/env bash
# One-time setup of the free toolchain. Safe to run again: it skips what is already there.
#
#   vdi-studio setup            (or: bash bin/setup.sh)
#
# Installs into runtime/ inside this repo (git-ignored):
#   venv/                      Python with numpy, Pillow, faster-whisper, sherpa-onnx, onnxruntime, OpenCV and VDI with its
#                              release-gate extras (the quality gate, github.com/ASV-Labs/vdi)
#   vdi/                       VDI source (pinned by VDI_REF, default main)
#   remotion-4.0.548/          one shared Remotion install; new projects link their node_modules here
# into ~/.cache/vdi-studio: the Whisper small model (about 250 MB, for captions and the script check), NVIDIA's
# Parakeet TDT 0.6B v2 int8 (about 480 MB download, the second speech model that checks Whisper; CC BY 4.0) and
# Microsoft's DNSMOS P.835 model (1 MB, voice quality score; CC BY 4.0), and links bin/vdi-studio into ~/.local/bin.
#
# Needs: git, ffmpeg, tesseract, node 18+, python 3.10-3.13. macOS: brew install ffmpeg tesseract node python@3.12
# Debian/Ubuntu: sudo apt-get install ffmpeg tesseract-ocr nodejs npm python3-venv
# Env: SKIP_WHISPER=1 skips speech models (the gate then skips its script check). SKIP_PARAKEET=1 skips only the
# second model (the listen list is then the whole take). VDI_REF=<tag|sha> pins VDI.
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
# onnxruntime: DNSMOS; opencv 4.x: face detection (OpenCV 5 drops the Haar cascades); sherpa-onnx: Parakeet
"$RT/venv/bin/pip" install -q onnxruntime "opencv-python-headless>=4.8,<5" scipy pytesseract
[ "${SKIP_WHISPER:-0}" = 1 ] || "$RT/venv/bin/pip" install -q faster-whisper
[ "${SKIP_WHISPER:-0}" = 1 ] || [ "${SKIP_PARAKEET:-0}" = 1 ] || "$RT/venv/bin/pip" install -q sherpa-onnx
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

sha() { (shasum -a 256 "$1" 2>/dev/null || sha256sum "$1") | awk '{print $1}'; }
C="$HOME/.cache/vdi-studio"; mkdir -p "$C"

say "DNSMOS P.835 (voice quality score, Microsoft, CC BY 4.0)"
D="${DNSMOS_MODEL:-$C/dnsmos-sig_bak_ovr.onnx}"
if [ -f "$D" ]; then echo "already at $D"; else
  curl -fsSL -o "$D.part" https://raw.githubusercontent.com/microsoft/DNS-Challenge/master/DNSMOS/DNSMOS/sig_bak_ovr.onnx
  [ "$(sha "$D.part")" = "269fbebdb513aa23cddfbb593542ecc540284a91849ac50516870e1ac78f6edd" ] || { rm -f "$D.part"; echo "DNSMOS checksum mismatch" >&2; exit 1; }
  mv "$D.part" "$D"; echo "downloaded and verified"
fi

if [ "${SKIP_WHISPER:-0}" != 1 ] && [ "${SKIP_PARAKEET:-0}" != 1 ]; then
  say "Parakeet TDT 0.6B v2 int8 (second speech model, NVIDIA, CC BY 4.0; via sherpa-onnx)"
  P="${PARAKEET_MODEL:-$C/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8}"
  if [ -f "$P/encoder.int8.onnx" ]; then echo "already at $P"; else
    curl -fsSL https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8.tar.bz2 \
      | tar xj -C "$(dirname "$P")"
    [ "$(basename "$P")" = sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8 ] || mv "$(dirname "$P")/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8" "$P"
    rm -rf "$P/test_wavs"
    while read -r want f; do
      [ "$(sha "$P/$f")" = "$want" ] || { echo "Parakeet checksum mismatch on $f; deleting it" >&2; rm -rf "$P"; exit 1; }
    done <<'SUMS'
92a10bd9c23936ea0566c29f963bc57c2a5df4261b6a8921c39abea66557ca8b encoder.int8.onnx
4d097bae3bac5c96018d5293ba39f1b657296102b142affda40378f38b020f41 decoder.int8.onnx
77a29f3e5ac7d37074e0af465391b80f314015d5b97f0f90c6c7767f1d56f428 joiner.int8.onnx
ec182b70dd42113aff6c5372c75cac58c952443eb22322f57bbd7f53977d497d tokens.txt
SUMS
    echo "downloaded and verified"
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
