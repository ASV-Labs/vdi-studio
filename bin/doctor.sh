#!/usr/bin/env bash
# Check that every tool the workflow uses is installed. Prints OK or the one line that fixes it.
# Exit 1 if anything required is missing.     vdi-studio doctor
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RT="$ROOT/runtime"
REMOTION_VER="4.0.548"
export PATH="$RT/venv/bin:$HOME/.local/bin:$PATH"
bad=0
ok()   { printf '  OK    %-16s %s\n' "$1" "$2"; }
miss() { printf '  MISS  %-16s %s\n' "$1" "$2"; bad=1; }
opt()  { printf '  --    %-16s %s\n' "$1" "$2"; }
if [ "$(uname)" = Darwin ]; then pm="brew install"; else pm="sudo apt-get install"; fi
echo "vdi-studio toolchain ($ROOT)"
command -v v2 >/dev/null && ok v2 "$(v2 --version 2>/dev/null)" || miss v2 "curl -fsSL https://v2.video/install.sh | sh   (then add ~/.local/bin to PATH)"
command -v git >/dev/null && ok git "$(git --version)" || miss git "$pm git"
command -v ffmpeg >/dev/null && ok ffmpeg "$(ffmpeg -version | head -1 | cut -d' ' -f1-3)" || miss ffmpeg "$pm ffmpeg"
command -v tesseract >/dev/null && ok tesseract "$(tesseract --version 2>&1 | head -1)" || miss tesseract "$pm tesseract   (VDI reads on-screen text with it)"
if command -v node >/dev/null && [ "$(node -p 'process.versions.node.split(".")[0]')" -ge 18 ]; then ok node "$(node -v)"; else miss node "$pm node   (18 or newer)"; fi
[ -d "$RT/remotion-$REMOTION_VER/node_modules/@remotion/cli" ] && ok remotion "$REMOTION_VER shared install" || miss remotion "vdi-studio setup"
[ -x "$RT/venv/bin/python3" ] && "$RT/venv/bin/python3" -c "import numpy" 2>/dev/null && ok python "$("$RT/venv/bin/python3" --version) + numpy (runtime/venv)" \
  || miss python "vdi-studio setup"
command -v vdi >/dev/null && ok vdi "$(vdi --version 2>/dev/null)" || miss vdi "vdi-studio setup"
if "$RT/venv/bin/python3" -c "import faster_whisper" 2>/dev/null; then ok faster-whisper "installed"; else opt faster-whisper "not installed: the gate skips its script check (vdi-studio setup installs it)"; fi
M="${WHISPER_MODEL:-$HOME/.cache/vdi-studio/whisper-small-ct2}"
if [ -f "$M/model.bin" ]; then ok whisper-model "$M"; else opt whisper-model "not found at $M: needed for transcribe and the script check (vdi-studio setup)"; fi
P="${PARAKEET_MODEL:-$HOME/.cache/vdi-studio/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8}"
if [ -f "$P/encoder.int8.onnx" ] && "$RT/venv/bin/python3" -c "import sherpa_onnx" 2>/dev/null; then ok parakeet "second speech model: $P"
else opt parakeet "not installed: the gate's listen list is then the whole take (vdi-studio setup)"; fi
D="${DNSMOS_MODEL:-$HOME/.cache/vdi-studio/dnsmos-sig_bak_ovr.onnx}"
if [ -f "$D" ] && "$RT/venv/bin/python3" -c "import onnxruntime, cv2; cv2.CascadeClassifier" 2>/dev/null; then ok review "DNSMOS + OpenCV (automated review)"
else opt review "DNSMOS model or onnxruntime/opencv missing: the review checks show NOT_RUN (vdi-studio setup)"; fi
command -v vdi-studio >/dev/null && ok vdi-studio "on PATH" || opt vdi-studio "not on PATH: run vdi-studio setup, or use $ROOT/bin/vdi-studio"
command -v claude >/dev/null && opt claude "Claude Code found (optional: claude mcp add vdi -- vdi mcp)" || opt agent "any coding agent works; see AGENTS.md"
[ $bad = 0 ] && echo "All set." || echo "Fix the MISS lines, then run this again."
exit $bad
