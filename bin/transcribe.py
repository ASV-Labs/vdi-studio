#!/usr/bin/env python3
"""Word-timed transcript of any video or audio file, offline and free, from one model or two that check each other.

  vdi-studio transcribe <media> <out.json> [--vocab "Product names, MCP"] [--script script.txt] [--single]

Used twice in the workflow:
  1. On a raw take, before editing: talking-head projects cut by these word times (src/data/words-raw.json).
  2. On a finished render, for the gate: vdi check --transcript <out.json> --script src/script.txt

Two models, when both are installed (`vdi-studio setup` fetches both):
  - Whisper small (faster-whisper, CTranslate2), the word timings;
  - NVIDIA Parakeet TDT 0.6B v2 (sherpa-onnx, ONNX), a different architecture trained on different data, so the
    two rarely mishear the same word the same way.
Where they agree, the word stands. Where they differ, the spot is "disputed": it goes on the listen list in
<out>.consensus.json (both readings, the script's words, the time), and `vdi-studio ship` puts each one in the ship
notes as a box a person ticks after listening. Only agreement clears a word. For the transcript itself, a reading that
matches the script is kept (so one model's mishearing doesn't fail the script diff), else Whisper's. --single (or a missing second model) falls back to Whisper alone.

Output: [{"start", "end", "text", "words": [{"w", "s", "e", "p"}]}] (VDI reads the "text" fields).
Needs: pip install faster-whisper sherpa-onnx numpy, and ffmpeg. Models, found in this order:
  Whisper:  --model, $WHISPER_MODEL, ~/.cache/vdi-studio/whisper-small-ct2
  Parakeet: $PARAKEET_MODEL, ~/.cache/vdi-studio/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8
"""
import argparse, difflib, json, os, re, subprocess, sys
from pathlib import Path

CACHE = Path.home() / ".cache/vdi-studio"
PARAKEET = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"


def norm(w):
    w = w.lower().replace("’", "'").strip()
    return re.sub(r"[^a-z0-9']+", "", w)


def whisper_words(pcm, model_dir, vocab):
    import numpy as np
    from faster_whisper import WhisperModel
    m = WhisperModel(model_dir, device="cpu", compute_type="int8")
    segs, _ = m.transcribe(np.frombuffer(pcm, np.float32), language="en", word_timestamps=True, beam_size=5,
                           condition_on_previous_text=False, vad_filter=True, initial_prompt=vocab or None)
    return [{"w": w.word.strip(), "s": round(w.start, 3), "e": round(w.end, 3), "p": round(w.probability, 3)}
            for s in segs for w in s.words if w.word.strip()]


def parakeet_words(pcm, model_dir):
    """Parakeet over ~25 s chunks cut at the quietest 100 ms near each boundary. Tokens that start with a space start
    a word; a word runs to the next word's first token."""
    import numpy as np
    import sherpa_onnx
    d = Path(model_dir)
    rec = sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=str(d / "encoder.int8.onnx"), decoder=str(d / "decoder.int8.onnx"), joiner=str(d / "joiner.int8.onnx"),
        tokens=str(d / "tokens.txt"), model_type="nemo_transducer", num_threads=max(1, min(4, os.cpu_count() or 1)))
    x = np.frombuffer(pcm, np.float32)
    sr, cuts, pos = 16000, [0], 0
    while len(x) - pos > 30 * sr:
        lo, hi = pos + 22 * sr, pos + 28 * sr
        h = int(0.1 * sr)
        e = [float(np.mean(x[i:i + h] ** 2)) for i in range(lo, hi, h // 2)]
        pos = lo + int(np.argmin(e)) * (h // 2) + h // 2
        cuts.append(pos)
    cuts.append(len(x))
    words = []
    for a, b in zip(cuts, cuts[1:]):
        st = rec.create_stream()
        st.accept_waveform(sr, x[a:b])
        rec.decode_stream(st)
        toks, ts = st.result.tokens, st.result.timestamps
        cur = None
        for tok, t in zip(toks, ts):
            t = a / sr + float(t)
            if tok.startswith(" ") or cur is None:
                if cur:
                    words.append(cur)
                cur = {"w": tok.strip(), "s": round(t, 3), "e": round(t + 0.08, 3)}
            else:
                cur["w"] += tok
                cur["e"] = round(t + 0.08, 3)
        if cur:
            words.append(cur)
    for w0, w1 in zip(words, words[1:]):
        w0["e"] = round(min(w1["s"], max(w0["e"], w0["s"] + 0.1)), 3)
    return [w for w in words if norm(w["w"])]


def consensus(W, P, script_text):
    """Merge Whisper (W) and Parakeet (P) words. Returns (words, report)."""
    wn, pn = [norm(w["w"]) for w in W], [norm(w["w"]) for w in P]
    sn = [norm(s) for s in script_text.split()] if script_text else []
    sn = [s for s in sn if s]
    # where each Whisper word sits in the script (equal blocks only)
    w2s = {}
    if sn:
        for blk in difflib.SequenceMatcher(None, wn, sn, autojunk=False).get_matching_blocks():
            for k in range(blk.size):
                w2s[blk.a + k] = blk.b + k
    out, rep = [], {"models": ["whisper-small (faster-whisper)", "parakeet-tdt-0.6b-v2 (sherpa-onnx)"],
                    "words": len(W), "agreed": 0, "disputed": []}
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, wn, pn, autojunk=False).get_opcodes():
        if tag == "equal":
            out += W[i1:i2]
            rep["agreed"] += i2 - i1
            continue
        t = W[i1]["s"] if i1 < len(W) else (P[j1]["s"] if j1 < len(P) else 0.0)
        wtxt, ptxt = " ".join(w["w"] for w in W[i1:i2]), " ".join(w["w"] for w in P[j1:j2])
        seg = None
        if sn:  # the script words between the nearest anchored Whisper words either side of this span
            a = max([w2s[k] for k in range(0, i1) if k in w2s] or [-1])
            b = min([w2s[k] for k in range(i2, len(W)) if k in w2s] or [len(sn)])
            seg = sn[a + 1:b]
        pm = seg is not None and [norm(w["w"]) for w in P[j1:j2]] == seg
        wm = seg is not None and [norm(w["w"]) for w in W[i1:i2]] == seg
        if pm and not wm and j2 > j1:
            # Parakeet heard the script where Whisper didn't: keep Parakeet's words (timed inside Whisper's gap). The
            # script diff then passes this spot, and the listen list below is what stops it passing unheard.
            s0 = W[i1 - 1]["e"] if i1 > 0 else P[j1]["s"]
            s1 = W[i2]["s"] if i2 < len(W) else P[j2 - 1]["e"]
            for w in P[j1:j2]:
                out.append({"w": w["w"], "s": max(s0, w["s"]), "e": min(s1, w["e"]) if s1 > s0 else w["e"], "p": 0.0})
        else:
            out += W[i1:i2]
        rep["disputed"].append({"t": round(t, 2), "whisper": wtxt, "parakeet": ptxt,
                                **({"script": " ".join(seg), "matches_script": "parakeet" if pm else "whisper" if wm else "neither"}
                                   if seg is not None else {})})
    return out, rep


def segments(words, gap=0.6):
    segs, cur = [], []
    for w in words:
        if cur and (w["s"] - cur[-1]["e"] > gap or cur[-1]["w"][-1:] in ".?!"):
            segs.append(cur); cur = []
        cur.append(w)
    if cur:
        segs.append(cur)
    return [{"start": round(s[0]["s"], 3), "end": round(s[-1]["e"], 3), "text": " ".join(w["w"] for w in s),
             "words": s} for s in segs]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("media")
    ap.add_argument("out")
    ap.add_argument("--vocab", default="", help="names and jargon the speaker uses, to help spelling")
    ap.add_argument("--script", default=None, help="the script, so a disagreement one model resolves to it is settled")
    ap.add_argument("--model", default=None)
    ap.add_argument("--single", action="store_true", help="Whisper only")
    a = ap.parse_args()

    model_dir = a.model or os.environ.get("WHISPER_MODEL") or str(CACHE / "whisper-small-ct2")
    if not Path(model_dir, "model.bin").is_file():
        sys.exit(f"no Whisper model at {model_dir}. Run `vdi-studio setup` once (see the docstring of this file).")
    try:
        import numpy  # noqa: F401
        import faster_whisper  # noqa: F401
    except ImportError:
        sys.exit("missing Python packages: pip install faster-whisper numpy")
    para_dir = os.environ.get("PARAKEET_MODEL") or str(CACHE / PARAKEET)
    two = not a.single and Path(para_dir, "encoder.int8.onnx").is_file()
    if two:
        try:
            import sherpa_onnx  # noqa: F401
        except ImportError:
            two = False
    # Decode with ffmpeg ourselves: faster-whisper's own decoder (PyAV) breaks on some builds.
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", a.media, "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    W = whisper_words(pcm, model_dir, a.vocab)
    rep_path = Path(str(a.out).removesuffix(".json") + ".consensus.json")
    if two:
        P = parakeet_words(pcm, para_dir)
        script = Path(a.script).read_text() if a.script and Path(a.script).is_file() else ""
        words, rep = consensus(W, P, script)
        rep_path.write_text(json.dumps(rep, indent=1))
    else:
        words = W
        rep_path.write_text(json.dumps({"models": ["whisper-small (faster-whisper)"], "single_model": True,
                                        "note": "second model not installed: run `vdi-studio setup`"}, indent=1))
    out = segments(words)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, indent=1))
    for s in out:
        print(f"{s['start']:7.2f}-{s['end']:7.2f}  {s['text']}")
    if two:
        print(f"consensus: {rep['agreed']}/{rep['words']} words agreed by both models; "
              f"{len(rep['disputed'])} disputed (listen)")
        for d in rep["disputed"]:
            print(f"  listen {d['t']:7.2f}s  whisper: {d['whisper']!r}  parakeet: {d['parakeet']!r}"
                  + (f"  script: {d['script']!r} (matches {d['matches_script']})" if "script" in d else ""))


if __name__ == "__main__":
    main()
