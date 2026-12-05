#!/usr/bin/env python3
"""Word-timed transcript of any video or audio file, offline and free.

  vdi-studio transcribe <media> <out.json> [--vocab "Product names, MCP"] [--model DIR]

Used twice in the workflow:
  1. On a raw take, before editing: talking-head projects cut by these word times (src/data/words-raw.json).
  2. On a finished render, for the gate: vdi check --transcript <out.json> --script src/script.txt

Output: [{"start", "end", "text", "words": [{"w", "s", "e", "p"}]}] (VDI reads the "text" fields).
Needs: pip install faster-whisper numpy, and ffmpeg. Model: a faster-whisper (CTranslate2) folder, found in this order:
  --model, $WHISPER_MODEL, ~/.cache/vdi-studio/whisper-small-ct2. `vdi-studio setup` downloads it once, or:
  hf download Systran/faster-whisper-small --local-dir ~/.cache/vdi-studio/whisper-small-ct2
"""
import argparse, json, os, subprocess, sys
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("media")
ap.add_argument("out")
ap.add_argument("--vocab", default="", help="names and jargon the speaker uses, to help spelling")
ap.add_argument("--model", default=None)
a = ap.parse_args()

model_dir = a.model or os.environ.get("WHISPER_MODEL") or str(Path.home() / ".cache/vdi-studio/whisper-small-ct2")
if not Path(model_dir, "model.bin").is_file():
    sys.exit(f"no Whisper model at {model_dir}. See the docstring at the top of this file for the one-time download.")
try:
    import numpy as np
    from faster_whisper import WhisperModel
except ImportError:
    sys.exit("missing Python packages: pip install faster-whisper numpy")

# Decode with ffmpeg ourselves: faster-whisper's own decoder (PyAV) breaks on some builds.
pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", a.media, "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                     capture_output=True, check=True).stdout
m = WhisperModel(model_dir, device="cpu", compute_type="int8")
segs, _ = m.transcribe(np.frombuffer(pcm, np.float32), language="en", word_timestamps=True, beam_size=5,
                       condition_on_previous_text=False, vad_filter=True, initial_prompt=a.vocab or None)
out = [{"start": round(s.start, 3), "end": round(s.end, 3), "text": s.text.strip(),
        "words": [{"w": w.word, "s": round(w.start, 3), "e": round(w.end, 3), "p": round(w.probability, 3)} for w in s.words]}
       for s in segs]
Path(a.out).parent.mkdir(parents=True, exist_ok=True)
Path(a.out).write_text(json.dumps(out, indent=1))
for s in out:
    print(f"{s['start']:7.2f}-{s['end']:7.2f}  {s['text']}")
