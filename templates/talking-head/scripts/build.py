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
import json, os, re, subprocess, sys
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


def decay_end(e, limit):
    """Where a word's sound really stops: follow the level (6 dB under the voice threshold) or the bright energy past
    Whisper's end, up to `limit`. Plosives and 's' tails run 100-200 ms past the word box (release gate: word endings)."""
    i, stop = int(e * 100), int(min(limit, len(audio) / SR) * 100)
    while i < stop and (env[i] > SPEECH - 6 or hf[i] > HF_SPEECH):
        i += 1
    return i / 100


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
    # the last word: hold `tail` seconds after its sound really ends (not after Whisper's word box), so the hold is the
    # same for a crisp synthetic voice and a webcam voice with a long decay
    src_out = (decay_end(ws[-1]["e"], ws[-1]["e"] + 0.6) + A.get("tail", 0.75)) if n == last else ws[-1]["e"] + A.get("post_pad", 0.25)
    if n != last:  # never let the pad run into the next word in the take (a dropped word leaks in)
        cap_ = max(ws[-1]["e"] + 0.02, ws[-1]["next_s"] - 0.03)
        src_out = min(max(src_out, decay_end(ws[-1]["e"], ws[-1]["e"] + 0.5) + 0.06), cap_)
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


def denoise(x, noise, reduce_db=18.0, over=1.5, N=1024):
    """Spectral noise reduction from a measured room-tone profile (Wiener gain, smoothed across 5 bins and with a
    60 ms release so it doesn't 'chirp'), never cutting more than reduce_db. ffmpeg's afftdn barely moved a webcam
    room (12.5 dB voice-to-room before and after); this takes the same take to ~28 dB with speech level within 1 dB."""
    if reduce_db <= 0:
        return x
    H, w = N // 4, np.hanning(N)

    def stft(y):
        y = np.pad(y, (N, N))
        idx = np.arange(N)[None, :] + H * np.arange((len(y) - N) // H + 1)[:, None]
        return np.fft.rfft(y[idx] * w, axis=1)

    noise_psd = np.mean(np.abs(stft(noise)) ** 2, axis=0)
    X = stft(x)
    snr = np.maximum(np.abs(X) ** 2 / (over * noise_psd + 1e-20) - 1, 0)
    g = snr / (snr + 1)
    k = np.ones(5) / 5
    g = np.apply_along_axis(lambda r: np.convolve(r, k, "same"), 1, g)
    rel = np.exp(-H / SR / 0.06)
    for i in range(1, len(g)):
        g[i] = np.maximum(g[i], rel * g[i - 1])
    y = np.fft.irfft(X * np.maximum(g, 10 ** (-reduce_db / 20)), n=N, axis=1) * w
    out = np.zeros(len(y) * H + N)
    for i, fr in enumerate(y):
        out[i * H:i * H + N] += fr
    return (out / (np.sum(w ** 2) / H))[N:N + len(x)]


take_audio = audio.astype(np.float64)
room_raw = take_audio[int(room[0] * SR):int(room[1] * SR)]
if len(room_raw) < SR // 4:
    die(f"audio.room_tone {room} is shorter than 0.25 s")
nr = A.get("denoise_db", 18)
voice_dn = denoise(ff_audio(tmp).astype(np.float64), room_raw, nr)[:int(round(total * SR))]
room_dn = denoise(room_raw, room_raw, nr)
if A.get("gate"):
    print("note: audio.gate is no longer used; room_fill replaces it")


def rms_db(x):
    return 10 * np.log10(np.mean(np.square(x, dtype=np.float64)) + 1e-12)


def room_bed(n, seed=1):
    """A seamless room-tone bed of n samples: random slices of the room tone, overlap-added with sine windows
    (equal power at every sample, so the floor doesn't ripple and a 1 s clip doesn't audibly loop)."""
    L = min(len(room_dn), SR // 2) & ~1
    hop, w = L // 2, np.sin(np.pi * (np.arange(L) + 0.5) / L)
    rng, out = np.random.default_rng(seed), np.zeros(n + 2 * L)
    for i in range(0, n + hop, hop):
        s = rng.integers(0, len(room_dn) - L + 1)
        out[i:i + L] += room_dn[s:s + L] * w
    return out[hop:hop + n]


# 1. Speech leveller (what dialogue editors and podcast tools do): ride the voice towards one steady level, so a
#    sentence that trails off doesn't sit 6 to 8 dB under the next one's first word once the pause between them is
#    cut. The level is read on the words only (pauses and breaths don't count), over ~0.4 s, and the correction is
#    capped (audio.level_match_db, default 6) and smoothed, so emphasis inside a phrase survives. 0 turns it off.
word_spans = [(w["t"], w["end"]) for c in cut for w in c["words"]]


def words_db(t0, t1):
    parts = [voice_dn[int(max(s, t0) * SR):int(min(e, t1) * SR)] for s, e in word_spans if e > t0 and s < t1]
    x = np.concatenate(parts) if parts else np.zeros(0)
    return rms_db(x) if len(x) > SR * 0.15 else None


cap = A.get("level_match_db", 6.0)
strength = A.get("level_strength", 0.8)
hop = int(0.01 * SR)
nfr = len(voice_dn) // hop
is_word = np.zeros(nfr, bool)
for s, e in word_spans:
    is_word[int(s * 100):int(e * 100) + 1] = True
fr_pow = np.mean(voice_dn[:nfr * hop].reshape(nfr, hop) ** 2, axis=1)
win = 40  # 0.4 s
num = np.convolve(fr_pow * is_word, np.ones(win), "same")
den_ = np.convolve(is_word.astype(float), np.ones(win), "same")
have = den_ >= win * 0.25
lvl = np.where(have, 10 * np.log10(num / np.maximum(den_, 1) + 1e-12), np.nan)
target = float(np.nanmedian(lvl[is_word & have])) if (is_word & have).any() else 0.0
g_db = np.where(have, np.clip((target - lvl) * strength, -cap, cap), np.nan) if cap else np.zeros(nfr)
idx = np.arange(nfr)
ok = ~np.isnan(g_db)
g_db = np.interp(idx, idx[ok], g_db[ok]) if ok.any() else np.zeros(nfr)
k = np.hanning(31); k /= k.sum()  # ~0.3 s smoothing: no pumping, no clicks
g_db = np.convolve(np.pad(g_db, 15, mode="edge"), k, "valid")
gain = np.repeat(10 ** (g_db / 20), hop)
gain = np.pad(gain, (0, len(voice_dn) - len(gain)), mode="edge")
voice_lv = voice_dn * gain

n = len(cut)

# 2. Room-tone fill: between words, fade the take's own noise out and lay one continuous room-tone bed at the
#    take's natural (denoised) room level. Every pause then has the same floor, whichever part of the take or
#    which take it came from, so floors can't step at joins. The bed is never louder than the real room, so it
#    can't hide speech from the gate (the trap a louder bed fell into in testing).
fill = A.get("room_fill", True)
bed = room_bed(len(voice_lv)) * 10 ** (A.get("bed_db", 0 if fill else -6) / 20)
if fill:
    keep = np.zeros(len(voice_lv))
    pre, post = A.get("fill_pre", 0.06), A.get("fill_post", 0.25)  # keep breath before and decay after each word
    for s, e in word_spans:
        keep[max(0, int((s - pre) * SR)):int((e + post) * SR)] = 1.0
    for c in cut[:-1]:  # and the whole tail the cut kept after each segment's last word (its decay, found by the cut)
        if c["words"]:
            keep[int(c["words"][-1]["end"] * SR):int((c["out"] + c["dur"]) * SR)] = 1.0
    f = int(0.025 * SR)
    k = np.hanning(f * 2 + 1); k /= k.sum()
    keep = np.clip(np.convolve(np.pad(keep, f, mode="edge"), k, "valid")[:len(keep)], 0, 1)
    mix = voice_lv * keep + bed * np.sqrt(1 - keep ** 2)  # equal-power crossfade between take noise and bed
else:
    mix = voice_lv + bed


def join_steps(y):
    """Speech level either side of each join, measured the way VDI's G-JOIN-LEVEL does (20 ms frames, speech =
    above max(floor + 12, peak - 30) dB, runs of 3+ frames, power mean over 1 s each side)."""
    h = int(0.02 * SR); m = len(y) // h
    db = 10 * np.log10(np.mean(y[:m * h].reshape(m, h).astype(np.float64) ** 2, axis=1) + 1e-12)
    thr = max(np.percentile(db, 10) + 12, np.percentile(db, 95) - 30)
    sm = db > thr
    i = 0
    while i < m:  # drop runs shorter than 3 frames
        if sm[i]:
            j = i
            while j < m and sm[j]:
                j += 1
            if j - i < 3:
                sm[i:j] = False
            i = j
        else:
            i += 1
    pm = lambda v: 10 * np.log10(np.mean(10 ** (v / 10)))
    out = []
    for k in range(1, n):
        t = cut[k]["out"]
        a0, a1, b0, b1 = int((t - 1.0) / 0.02), int((t - 0.04) / 0.02), int((t + 0.04) / 0.02), int((t + 1.0) / 0.02)
        s0, s1 = sm[max(a0, 0):a1], sm[b0:min(b1, m)]
        if s0.sum() * 0.02 >= 0.3 and s1.sum() * 0.02 >= 0.3:
            out.append((k, pm(db[b0:min(b1, m)][s1]) - pm(db[max(a0, 0):a1][s0])))
    return out


# 1b. Trim what the leveller leaves at each join. Each segment gets a gain at its start and one at its end, joined by
#     a straight line, so every join is trimmed on its own (half the step on each side) without dragging its
#     neighbours. Gains are capped at 4 dB and re-measured each pass, so a join is only ever nudged, never forced.
seg_a, seg_b = np.zeros(n), np.zeros(n)
if cap:
    for it in range(8):
        steps = join_steps(mix)
        if os.environ.get("BUILD_DEBUG"):
            print("join trim pass", it, "max step %.2f" % max([abs(s) for _, s in steps] or [0]),
                  "worst", max(steps, key=lambda s: abs(s[1])) if steps else None)
        if not steps or max(abs(s) for _, s in steps) < 1.0:
            break
        da, db_ = np.zeros(n), np.zeros(n)
        for k, s in steps:
            if abs(s) >= 0.5:
                da[k] -= s / 2
                db_[k - 1] += s / 2
        na, nb = np.clip(seg_a + da, -4, 4), np.clip(seg_b + db_, -4, 4)
        da, db_ = na - seg_a, nb - seg_b
        seg_a, seg_b = na, nb
        sg = np.zeros(len(mix))
        for c, ga, gb in zip(cut, da, db_):
            i0, i1 = int(c["out"] * SR), min(len(sg), int((c["out"] + c["dur"]) * SR))
            if i1 > i0:
                sg[i0:i1] = np.linspace(ga, gb, i1 - i0)
        r = int(0.03 * SR); kk = np.hanning(r * 2 + 1); kk /= kk.sum()
        sg = np.convolve(np.pad(sg, r, mode="edge"), kk, "valid")[:len(mix)]
        voice_lv = voice_lv * 10 ** (sg / 20)
        mix = voice_lv * keep + bed * np.sqrt(1 - keep ** 2) if fill else voice_lv + bed
# 3. The end: once the last word's sound has decayed, fade the bed down 20 dB over 0.3 s, so the file ends on the word's own decay and
#    then quiet room tone (the release gate's ending check), never on a cut-off bed and never on digital zero.
last_end = max(e for _, e in word_spans) if word_spans else len(mix) / SR
i0 = int((decay_end(cut[-1]["src_in"] + last_end - cut[-1]["out"], len(audio) / SR) - cut[-1]["src_in"] + cut[-1]["out"] + 0.05) * SR)
if i0 < len(mix):
    fade = np.ones(len(mix))
    i1 = min(len(mix), i0 + int(0.3 * SR))
    fade[i0:i1] = 10 ** (np.linspace(0, -20, i1 - i0) / 20)
    fade[i1:] = 10 ** (-20 / 20)
    mix = voice_lv * keep + bed * np.sqrt(1 - keep ** 2) * fade if fill else voice_lv * fade + bed * fade
joins_checked = join_steps(mix)
den = scratch / "voice_mix.wav"
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", str(den)],
               input=mix.astype(np.float32).tobytes(), check=True)
print("room tone %s s: %.1f dB below the voice after %s dB noise reduction; leveller ride up to %.1f dB; "
      "largest speech step at a join %.1f dB (%d joins)" % (
    "-".join(f"{x:.1f}" for x in room), (words_db(0, total) or 0) - rms_db(room_dn), nr,
    float(np.abs(g_db).max()) if len(g_db) else 0.0, max([abs(s) for _, s in joins_checked] or [0]), len(joins_checked)))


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

# --- face exposure across jump cuts ------------------------------------------------------------------
# Webcams re-expose all the time, so two moments of one take can differ in brightness, and a jump cut between them
# reads as a flicker (VDI G-FACE-MATCH: face colour dE across a cut). Measure the face at both ends of every segment
# and give each segment a brightness ramp so both sides of every join meet in the middle. Ramps are capped at +-12 %;
# without OpenCV (vdi-studio setup installs it) this step is skipped and says so.
FACE_BOTTOMS = []  # where the face ends in the take (fraction of its height), for caption placement


def face_L(t):
    try:
        import cv2
    except ImportError:
        return None
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(TAKE), "-frames:v", "1", "-vf",
                          "scale=640:-2", "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True).stdout
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR) if raw else None
    if img is None:
        return None
    casc = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    fs = casc.detectMultiScale(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), 1.1, 6, minSize=(60, 60))
    if not len(fs):
        return None
    x, y, w, h = max(fs, key=lambda f: f[2] * f[3])
    FACE_BOTTOMS.append((y + h) / img.shape[0])
    return float(cv2.cvtColor(img[y + h // 4:y + h * 3 // 4, x + w // 4:x + w * 3 // 4], cv2.COLOR_BGR2LAB)[..., 0].mean())


match = A.get("face_match", True)
ends = []
if match:
    try:
        import cv2  # noqa: F401
        ends = [(face_L(c["src_in"] + 1.5 / FPS), face_L(c["src_in"] + c["dur"] - 1.5 / FPS)) for c in cut]
    except ImportError:
        print("face exposure match skipped: OpenCV not installed (vdi-studio setup)")
gain_in, gain_out = [1.0] * len(cut), [1.0] * len(cut)
for k in range(1, len(ends)):
    a, b = ends[k - 1][1], ends[k][0]
    if a and b:
        m = (a + b) / 2  # L* of 8-bit Lab; CSS brightness() scales sRGB, close enough to scale L* by the same factor
        gain_out[k - 1] = float(np.clip(m / a, 0.88, 1.12))
        gain_in[k] = float(np.clip(m / b, 0.88, 1.12))
if ends:
    worst = max([abs(gain_in[i] - 1) for i in range(len(cut))] + [abs(gain_out[i] - 1) for i in range(len(cut))])
    print(f"face exposure matched at {sum(1 for g in gain_in if g != 1.0)} joins (largest correction {worst:.0%})")
for c, gi, go in zip(cut, gain_in, gain_out):
    c["bright"] = [round(gi, 3), round(go, 3)]

timeline = {"title": spec.get("title", ""), "fps": FPS, "formats": spec.get("formats", ["9x16"]), "duration": round(total, 4),
            "take": {"file": "generated/take.mp4", "w": tw, "h": th, "face_center_x": spec["source"].get("face_center_x", 0.5),
                     "face_bottom": round(float(np.percentile(FACE_BOTTOMS, 90)), 3) if FACE_BOTTOMS else None},
            "segments": [{k: c[k] for k in ("beat", "src_in", "dur", "out", "bright")} for c in cut],
            "beats": beat_out, "captions": captions, "caption_style": spec["captions"], "brand": spec.get("brand", {}),
            "name_card": spec.get("name_card"), "end_card": spec.get("end_card"), "layout": spec.get("layout", {})}
(ROOT / "src/timeline.json").write_text(json.dumps(timeline, indent=1))
(ROOT / "src/script.txt").write_text("\n".join(b.get("caption", b["say"]) for b in spec["beats"]) + "\n")
print(f"built {len(cut)} segments, {len(captions)} caption cards, {total:.2f} s, formats {', '.join(timeline['formats'])}")
