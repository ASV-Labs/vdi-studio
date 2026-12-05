#!/usr/bin/env python3
"""Turn edit-spec.json + a word-timed transcript of the raw take into everything Remotion needs.

The edit is text: each beat in edit-spec.json says which words to keep. This script finds them in the take, cuts out
the pauses and the lines you dropped, crossfades every audio join, levels the room tone and sets loudness.

Writes (all remade on every run):
  assets/generated/take.mp4   the take as H.264 without audio, so Chrome can seek it frame by frame
  assets/generated/voice.wav  the cut dialogue: crossfaded joins, room-tone bed, -14 LUFS, true peak <= -1.5 dBTP
  src/timeline.json           segments, beats, screens, captions and cards in finished-video time
  src/script.txt              what is said in the finished video (VDI compares it with what it hears)

Run from anywhere: python3 scripts/build.py      Needs python3 + numpy, ffmpeg/ffprobe.
Make the transcript first:  vdi-studio transcribe assets/imported/<take> src/data/words-raw.json
"""
import json, re, subprocess, sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
spec = json.loads((ROOT / "edit-spec.json").read_text())
FPS = spec.get("fps", 30)
A = spec["audio"]
TAKE = ROOT / spec["source"]["take"]
SR = 48000


def die(msg):
    sys.exit(f"edit-spec.json: {msg}")


def run(cmd):
    subprocess.run(cmd, check=True)


if not TAKE.is_file():
    die(f"source.take {spec['source']['take']} not found (bring it in with `v2 import <file>`)")
WORDS = ROOT / spec["source"]["words"]
if not WORDS.is_file():
    die(f"source.words {spec['source']['words']} not found. Make it with: vdi-studio transcribe {spec['source']['take']} {spec['source']['words']}")


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,codec_name",
                          "-of", "json", str(path)], capture_output=True, text=True, check=True).stdout
    s = json.loads(out)["streams"][0]
    return s["width"], s["height"], s.get("codec_name")


def ff_audio(path, af=None):
    cmd = ["ffmpeg", "-v", "error", "-i", str(path)] + (["-af", af] if af else []) + ["-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    return np.frombuffer(subprocess.run(cmd, capture_output=True, check=True).stdout, np.float32)


HOP = int(SR * 0.01)


def env_db(x):  # level in dB per 10 ms
    return 20 * np.log10(np.sqrt(np.convolve(x ** 2, np.ones(HOP) / HOP, "same")[::HOP]) + 1e-9)


audio = ff_audio(TAKE)
env = env_db(audio)
SPEECH = np.percentile(env, 10) + 12  # 12 dB over the room tone counts as voice
# Word endings (s, t, f, sh) are quiet but bright: also count energy above 3.5 kHz, or the cut clips them
# (test 03: VDI's script diff heard "fast" as "fat" and "apps" as "app" when only the full-band level was used).
hf = env_db(ff_audio(TAKE, "highpass=f=3500:poles=2,highpass=f=3500:poles=2"))
HF_SPEECH = np.percentile(hf, 10) + 10


def refine(s, e):
    """Tighten a Whisper word box to where the voice is, counting full-band level OR bright energy as voice."""
    i0, i1 = int(max(s - 0.1, 0) * 100), int(min(e + 0.1, len(audio) / SR) * 100)
    loud = np.where((env[i0:i1] > SPEECH) | (hf[i0:i1] > HF_SPEECH))[0]
    if len(loud) == 0:
        return s, e
    return max(s - 0.1, (i0 + loud[0]) / 100), min(e + 0.1, (i0 + loud[-1] + 1) / 100)


def norm(w):
    return re.sub(r"[^a-z0-9']", "", w.lower().replace("’", "'"))


words = [w for seg in json.loads(WORDS.read_text()) for w in seg["words"]]
tokens = [norm(w["w"]) for w in words]

# --- match each beat's text to the take, in order ---------------------------------------------------
cursor, beats = 0, []
for b in spec["beats"]:
    want = [norm(t) for t in b["say"].split()]
    for i in range(cursor, len(tokens) - len(want) + 1):
        if tokens[i:i + len(want)] == want:
            break
    else:
        near = " ".join(w["w"].strip() for w in words[cursor:cursor + 25])
        die(f"beat {b['id']}: could not find '{b['say']}' in the take after word {cursor}. "
            f"Copy the words exactly as the transcript has them (fix spelling in \"caption\"). The take continues: {near} ...")
    shown = b.get("caption", b["say"]).split()  # "caption" fixes what the transcript misheard, word for word
    if len(shown) != len(want):
        die(f"beat {b['id']}: \"caption\" must have the same number of words as \"say\" ({len(shown)} vs {len(want)})")
    ws = []
    for k, w in enumerate(words[i:i + len(want)]):
        s, e = refine(w["s"], w["e"])
        nxt = words[i + k + 1]["s"] if i + k + 1 < len(words) else 1e9  # next word in the take, kept or not
        prv = words[i + k - 1]["e"] if i + k > 0 else 0.0
        ws.append({"text": shown[k], "s": s, "e": e, "next_s": nxt, "prev_e": prv})
    beats.append({**b, "words": ws})
    cursor = i + len(want)

# --- cut list: one segment per run of words, split where the speaker paused too long ----------------
segments = []
for bi, b in enumerate(beats):
    run_ = [b["words"][0]]
    for w in b["words"][1:]:
        if w["s"] - run_[-1]["e"] > A.get("max_gap", 0.3):
            segments.append((bi, run_)); run_ = [w]
        else:
            run_.append(w)
    segments.append((bi, run_))

last = len(segments) - 1
cut, t_out = [], 0.0
for n, (bi, ws) in enumerate(segments):
    src_in = ws[0]["s"] - A.get("pre_pad", 0.08)
    src_in = max(src_in, min(ws[0]["s"] - 0.02, ws[0]["prev_e"] + 0.03))  # never back into the previous word
    src_out = ws[-1]["e"] + (A.get("tail", 0.9) if n == last else A.get("post_pad", 0.16))
    if n != last:  # never let the pad run into the next word in the take (a dropped word leaks in)
        src_out = min(src_out, max(ws[-1]["e"] + 0.02, ws[-1]["next_s"] - 0.03))
    src_in = round(src_in * FPS) / FPS  # whole frames, so picture and sound cut together
    dur = round((src_out - src_in) * FPS) / FPS
    dur = max(dur, A.get("min_shot", 0.5))  # no flash shots (VDI G-SHOT-MIN: >= 12 frames)
    cut.append({"beat": bi, "src_in": src_in, "dur": dur, "out": t_out,
                "words": [{"text": w["text"], "t": t_out + (w["s"] - src_in), "end": t_out + (w["e"] - src_in)} for w in ws]})
    t_out += dur
total = t_out

# --- audio: crossfade every join, level the room tone, set loudness ---------------------------------
scratch = ASSETS / "scratch/build"
scratch.mkdir(parents=True, exist_ok=True)
(ASSETS / "generated").mkdir(parents=True, exist_ok=True)
XF = 0.012
parts, labels = [], []
for n, c in enumerate(cut):
    pad = XF if n < last else 0
    parts.append(f"[0:a]atrim={c['src_in']:.4f}:{c['src_in'] + c['dur'] + pad:.4f},asetpts=N/SR/TB,aresample={SR}[a{n}]")
    labels.append(f"a{n}")
chain, cur = [], labels[0]
for n in range(1, len(labels)):
    chain.append(f"[{cur}][{labels[n]}]acrossfade=d={XF}:c1=tri:c2=tri[x{n}]")
    cur = f"x{n}"
tmp = scratch / "voice_cut.wav"
run(["ffmpeg", "-v", "error", "-y", "-i", str(TAKE), "-filter_complex", ";".join(parts + chain), "-map", f"[{cur}]", "-ac", "1", str(tmp)])


def quietest_second():
    """The quietest 1 s of the take that has no words in it: the room tone to lay under every pause."""
    busy = np.zeros(len(env), bool)
    for w in words:
        busy[max(0, int(w["s"] * 100) - 20):int(w["e"] * 100) + 20] = True
    best, at = 1e9, 0
    for i in range(0, len(env) - 100, 10):
        if not busy[i:i + 100].any():
            m = env[i:i + 100].mean()
            if m < best:
                best, at = m, i
    return [at / 100, at / 100 + 1.0]


room = A.get("room_tone") or quietest_second()
dn = f"afftdn=nr={A.get('denoise_db', 12)}:nf=-50"
gate = f",agate=threshold={A['gate']}:range=0.1:attack=5:release=150" if A.get("gate") else ""
den = scratch / "voice_dn.wav"
run(["ffmpeg", "-v", "error", "-y", "-i", str(tmp), "-i", str(TAKE), "-filter_complex",
     f"[0:a]{dn}{gate}[v];[1:a]atrim={room[0]}:{room[1]},asetpts=N/SR/TB,aresample={SR},{dn},volume={A.get('bed_db', -6)}dB,"
     f"aloop=loop=-1:size={int((room[1] - room[0]) * SR)},atrim=0:{total:.4f}[b];[v][b]amix=inputs=2:normalize=0:duration=first",
     "-ac", "1", str(den)])


def measure(path):
    err = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", err)[-1]), float(re.findall(r"Peak:\s+(-?[\d.]+) dBFS", err)[-1])


st = scratch / "voice_st.wav"  # measure the stereo file that ships (mono reads differently once upmixed)
run(["ffmpeg", "-v", "error", "-y", "-i", str(den), "-ac", "2", "-ar", str(SR), str(st)])
target, ceiling = A.get("target_lufs", -14.0), A.get("true_peak", -1.5)
i, _ = measure(st)
gain = target - i
voice = ASSETS / "generated/voice.wav"
for _ in range(4):
    lim = 10 ** ((ceiling - 1.5) / 20)
    run(["ffmpeg", "-v", "error", "-y", "-i", str(st), "-af", f"volume={gain:.2f}dB,alimiter=limit={lim:.4f}:level=false:attack=2:release=40,aresample={SR}",
         "-ac", "2", "-ar", str(SR), "-t", f"{total:.4f}", str(voice)])
    i2, tp2 = measure(voice)
    if abs(i2 - target) <= 0.2 and tp2 <= ceiling - 0.2:
        break
    gain += target - i2
print("voice: %.1f LUFS, %.1f dBTP (room tone from %.1f-%.1f s)" % (*measure(voice), room[0], room[1]))

# --- picture: the take as seekable H.264, screens checked -------------------------------------------
tw, th, codec = probe(TAKE)
take_mp4 = ASSETS / "generated/take.mp4"
if not take_mp4.exists() or take_mp4.stat().st_mtime < TAKE.stat().st_mtime:
    vcodec = ["-c:v", "copy"] if codec == "h264" else ["-c:v", "libx264", "-crf", "16", "-preset", "medium", "-pix_fmt", "yuv420p"]
    run(["ffmpeg", "-v", "error", "-y", "-i", str(TAKE), "-an", *vcodec, "-movflags", "+faststart", str(take_mp4)])

for b in beats:
    sc = b.get("screen")
    if not sc:
        continue
    kind = sc.setdefault("kind", "image")
    if kind == "terminal":
        if not sc.get("lines"):
            die(f"beat {b['id']}: a terminal screen needs \"lines\"")
        continue
    if kind not in ("image", "video") or not sc.get("file"):
        die(f"beat {b['id']}: screen needs kind image|video|terminal and, for image/video, a \"file\" under assets/")
    p = ASSETS / sc["file"]
    if not p.is_file():
        die(f"beat {b['id']}: screen file assets/{sc['file']} not found")
    sc["w"], sc["h"], _ = probe(p)

# --- captions: up to N words per card, break after punctuation --------------------------------------
caps, cur_ = [], []
for w in [w for c in cut for w in c["words"]]:
    cur_.append(w)
    if len(cur_) >= spec["captions"].get("max_words", 3) or re.search(r"[.,!?]$", w["text"]):
        caps.append(cur_); cur_ = []
if cur_:
    caps.append(cur_)
captions = []
for i, c in enumerate(caps):
    start = c[0]["t"] - 0.05
    end = caps[i + 1][0]["t"] - 0.05 if i + 1 < len(caps) else c[-1]["end"] + 0.3
    captions.append({"start": round(start, 3), "end": round(end, 3), "words": [{"text": w["text"], "t": round(w["t"], 3)} for w in c]})

beat_out = []
for bi, b in enumerate(beats):
    segs = [c for c in cut if c["beat"] == bi]
    beat_out.append({"id": b["id"], "start": segs[0]["out"], "end": segs[-1]["out"] + segs[-1]["dur"], "screen": b.get("screen")})

for key in ("name_card", "end_card"):
    card = spec.get(key)
    if card and card.get("beat") not in [b["id"] for b in beats]:
        die(f"{key}.beat '{card.get('beat')}' is not a beat id")

timeline = {"title": spec.get("title", ""), "fps": FPS, "formats": spec.get("formats", ["9x16"]), "duration": round(total, 4),
            "take": {"file": "generated/take.mp4", "w": tw, "h": th, "face_center_x": spec["source"].get("face_center_x", 0.5)},
            "segments": [{k: c[k] for k in ("beat", "src_in", "dur", "out")} for c in cut],
            "beats": beat_out, "captions": captions, "caption_style": spec["captions"], "brand": spec.get("brand", {}),
            "name_card": spec.get("name_card"), "end_card": spec.get("end_card"), "layout": spec.get("layout", {})}
(ROOT / "src/timeline.json").write_text(json.dumps(timeline, indent=1))
(ROOT / "src/script.txt").write_text("\n".join(b.get("caption", b["say"]) for b in spec["beats"]) + "\n")
print(f"built {len(cut)} segments, {len(captions)} caption cards, {total:.2f} s, formats {', '.join(timeline['formats'])}")
