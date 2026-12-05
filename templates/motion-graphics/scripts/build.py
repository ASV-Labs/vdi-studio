#!/usr/bin/env python3
"""Turn edit-spec.json into everything Remotion needs. Run from anywhere: python3 scripts/build.py

Writes (all remade on every run, so v2 keeps them only as part of a version):
  assets/generated/mix.wav   music (or a generated score) + optional voice-over + SFX, at the spec's loudness target
  src/timeline.json          the spec, checked, with duration and audio file filled in
  src/script.txt             the voice-over script, if the spec has one (VDI compares it with what is said)

Needs: python3 with numpy, ffmpeg. Fails loudly (exit 1) with the reason when the spec is wrong.
"""
import json, re, subprocess, sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
spec = json.loads((ROOT / "edit-spec.json").read_text())
A = spec.get("audio", {})
SR = 48000
KINDS = {"title", "bullets", "lower-third", "media", "end"}
FORMATS = {"16x9", "9x16", "1x1", "4x5"}


def die(msg):
    sys.exit(f"edit-spec.json: {msg}")


def run(cmd):
    subprocess.run(cmd, check=True)


# --- check the spec -------------------------------------------------------------------------------
scenes = spec.get("scenes") or die("needs at least one scene")
if not spec.get("formats") or set(spec["formats"]) - FORMATS:
    die(f"formats must be a list drawn from {sorted(FORMATS)}")
for s in scenes:
    if s.get("kind") not in KINDS:
        die(f"scene {s.get('id')}: kind must be one of {sorted(KINDS)}")
    if not 0 <= s["start"] < s["end"]:
        die(f"scene {s.get('id')}: start must be >= 0 and before end")
    if s["kind"] == "media" and not (ASSETS / s["src"]).is_file():
        die(f"scene {s['id']}: media file assets/{s['src']} not found (import it with `v2 import <file>`)")
    if s["end"] - s["start"] < 1.0:
        die(f"scene {s['id']}: shorter than 1 s; VDI flags flash shots under 0.5 s and text needs time to read")
duration = float(spec.get("duration") or max(s["end"] for s in scenes))
bg = spec.get("background", {"kind": "gradient"})
if bg.get("kind") in ("image", "video") and not (ASSETS / bg["src"]).is_file():
    die(f"background file assets/{bg['src']} not found")


# --- audio ----------------------------------------------------------------------------------------
def score(dur, bpm=100, root=110.0):
    """A quiet, royalty-free bed made here: a minor-chord pad that breathes, a soft pulse on each beat, fades at both ends."""
    t = np.arange(int(dur * SR)) / SR
    pad = np.zeros_like(t)
    for ratio, amp in ((1, 0.30), (1.189, 0.18), (1.498, 0.20), (2, 0.10), (0.5, 0.22)):  # root, minor 3rd, 5th, octave, sub
        f = root * ratio
        pad += amp * (np.sin(2 * np.pi * f * t) + 0.3 * np.sin(2 * np.pi * f * 1.003 * t + 1.0))
    pad *= 0.75 + 0.25 * np.sin(2 * np.pi * t / 8.0)
    beat = 60.0 / bpm
    ph = (t % beat) / beat
    pulse = np.sin(2 * np.pi * root * 4 * t) * np.exp(-ph * 18) * 0.12
    noise = np.convolve(np.random.default_rng(7).uniform(-1, 1, len(t)), np.ones(40) / 40, "same") * np.exp(-ph * 9) * 0.25
    mono = pad + pulse + noise
    left, right = mono + 0.04 * np.roll(mono, 240), mono - 0.04 * np.roll(mono, 240)
    st = np.stack([left, right], 1)
    return (st / np.abs(st).max() * 0.5).astype(np.float32)


def measure(path):
    err = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", err)[-1]), float(re.findall(r"Peak:\s+(-?[\d.]+) dBFS", err)[-1])


scratch = ASSETS / "scratch/build"
scratch.mkdir(parents=True, exist_ok=True)
(ASSETS / "generated").mkdir(parents=True, exist_ok=True)
fi, fo = A.get("fade_in", 0.3), A.get("fade_out", 1.0)

music = A.get("music", "score")
mus = scratch / "music.wav"
if music == "score":
    sc = A.get("score", {})
    s = score(duration, sc.get("bpm", 100), sc.get("root_hz", 110.0))
    (scratch / "score.f32").write_bytes(s.tobytes())
    run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", str(scratch / "score.f32"), str(mus)])
elif music:
    src = ASSETS / music
    if not src.is_file():
        die(f"audio.music: assets/{music} not found (use \"score\" for a generated bed, or null for none)")
    # loop the track if it is shorter than the video, then trim to length
    run(["ffmpeg", "-v", "error", "-y", "-stream_loop", "-1", "-i", str(src), "-t", f"{duration:.3f}", "-ac", "2", "-ar", str(SR), str(mus)])
else:
    run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"anullsrc=r={SR}:cl=stereo", "-t", f"{duration:.3f}", str(mus)])

inputs, filters, mixes = ["-i", str(mus)], [
    f"[0:a]volume={A.get('music_db', 0)}dB,afade=t=in:d={fi},afade=t=out:st={max(0, duration - fo):.3f}:d={fo}[m]"], ["m"]
if A.get("vo"):
    vo = ASSETS / A["vo"]
    if not vo.is_file():
        die(f"audio.vo: assets/{A['vo']} not found")
    inputs += ["-i", str(vo)]
    d = int(A.get("vo_at", 0) * 1000)
    filters.append(f"[1:a]aresample={SR},adelay={d}|{d},apad,asplit=2[vo][key]")
    # duck the music under the voice so words stay clear
    filters[0] = filters[0].replace("[m]", "[m0]")
    filters.append(f"[m0][key]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=300[m]")
    mixes.append("vo")
for k, fx in enumerate(A.get("sfx", [])):
    p = ASSETS / fx["src"]
    if not p.is_file():
        die(f"audio.sfx[{k}]: assets/{fx['src']} not found")
    n = len(inputs) // 2
    inputs += ["-i", str(p)]
    d = int(fx["at"] * 1000)
    filters.append(f"[{n}:a]aresample={SR},volume={fx.get('db', 0)}dB,adelay={d}|{d}[s{k}]")
    mixes.append(f"s{k}")
graph = ";".join(filters) + ";" + "".join(f"[{m}]" for m in mixes) + f"amix=inputs={len(mixes)}:normalize=0:duration=first[out]"
mixed = scratch / "mix_raw.wav"
run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", graph, "-map", "[out]", "-ac", "2", "-ar", str(SR),
     "-t", f"{duration:.3f}", str(mixed)])

# loudness: measured gain to the target, then a limiter under the true-peak ceiling; re-measure and trim
target, ceiling = A.get("target_lufs", -14.0), A.get("true_peak", -1.5)
out = ASSETS / "generated/mix.wav"
i, _ = measure(mixed)
gain = target - i
for _ in range(4):
    lim = 10 ** ((ceiling - 1.5) / 20)
    run(["ffmpeg", "-v", "error", "-y", "-i", str(mixed), "-af",
         f"volume={gain:.2f}dB,alimiter=limit={lim:.4f}:level=false:attack=2:release=40,aresample={SR}",
         "-ac", "2", "-ar", str(SR), str(out)])
    i2, tp2 = measure(out)
    if abs(i2 - target) <= 0.3 and tp2 <= ceiling - 0.2:
        break
    gain += target - i2
print("mix: %.1f LUFS, %.1f dBTP" % measure(out))

# --- timeline for Remotion ------------------------------------------------------------------------
if A.get("vo_script"):
    (ROOT / "src/script.txt").write_text(A["vo_script"].strip() + "\n")
timeline = {"title": spec.get("title", ""), "fps": spec.get("fps", 30), "formats": spec["formats"], "duration": round(duration, 3),
            "brand": spec.get("brand", {}), "background": bg, "scenes": sorted(scenes, key=lambda s: s["start"]),
            "audio_file": "generated/mix.wav"}
(ROOT / "src/timeline.json").write_text(json.dumps(timeline, indent=1))
print(f"built {len(scenes)} scenes, {duration:.2f} s, formats {', '.join(spec['formats'])}")
