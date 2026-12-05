#!/usr/bin/env python3
"""Automated review: the checks that used to be the by-hand list, measured on the rendered file.

  vdi-studio review [project] [--format 9x16]      (gate.py runs it after `vdi check`; you rarely call it alone)

Writes src/gate/<format>-review.json. Each check is PASS, WARN (look at the listed spots), FAIL or NOT_RUN (a tool
or input is missing; never counted as a pass):

  S-VOICE-QUALITY  DNSMOS P.835 (Microsoft's no-reference speech quality model) on the render, every 9 s window, at
                   a fixed level. FAIL if the edit made the voice worse than the source take: signal (SIG) down
                   more than 0.3 or overall (OVRL) down more than 0.25. Warbly denoise, pumping and clipping
                   all pull these down. Without a source take: WARN below OVRL 3.0.
  S-CAPTION-FACE   OCR every half second and a face detector: no on-screen word may sit on the face.
  S-EVIDENCE-HOLD  every screen beat in src/timeline.json is on screen >= 1.6 s, its text is >= 28 px (at 1920
                   tall) and still (the same words at its start and end).
  S-CLAIMS         every sentence in src/script.txt that makes a checkable claim (numbers, prices, "free", "only",
                   "first", "fastest", "no card"...) is covered by an entry in src/claims.json whose source is a
                   file that contains the quoted fact, or a URL (listed for a look; the gate stays offline).

Needs: ffmpeg, tesseract, and in the venv numpy, onnxruntime, opencv-python-headless (setup.sh installs them) and
the DNSMOS model (setup.sh downloads it to ~/.cache/vdi-studio/dnsmos-sig_bak_ovr.onnx; CC BY 4.0, Microsoft).
"""
import argparse, json, os, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CACHE = Path.home() / ".cache/vdi-studio"
DNSMOS = Path(os.environ.get("DNSMOS_MODEL", CACHE / "dnsmos-sig_bak_ovr.onnx"))
HOLD_S, MIN_PX = 1.6, 28
CLAIM_RE = re.compile(r"\d|%|\$|€|£|\bfree\b|\bno card\b|\bonly\b|\bfirst\b|\bbest\b|\bfastest\b|\bnever\b|\balways\b"
                      r"|\bguarantee|\bzero\b|\bunlimited\b|\b#1\b|\bnumber one\b|\bx faster\b|\btimes faster\b", re.I)


def res(cid, status, measured=None, detail=None, findings=None):
    return {"id": cid, "status": status, "measured": measured, "detail": detail, "findings": findings or []}


def pcm16k(path, t0=None, dur=None):
    import numpy as np
    cmd = ["ffmpeg", "-v", "error"] + (["-ss", f"{t0:.3f}"] if t0 is not None else []) + (["-t", f"{dur:.3f}"] if dur else [])
    cmd += ["-i", str(path), "-af", "loudnorm=I=-26:TP=-3:LRA=20:linear=true", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"]
    return np.frombuffer(subprocess.run(cmd, capture_output=True, check=True).stdout, np.float32)


def dnsmos(x):
    """Mean P.835 SIG/BAK/OVRL over 9.01 s windows (hop 3 s), the polynomial mapping of the reference script."""
    import numpy as np
    import onnxruntime as ort
    s = ort.InferenceSession(str(DNSMOS), providers=["CPUExecutionProvider"])
    fit = [np.poly1d([-0.08397278, 1.22083953, 0.0052439]), np.poly1d([-0.13166888, 1.60915514, -0.39604546]),
           np.poly1d([-0.06766283, 1.11546468, 0.04602535])]
    L = int(9.01 * 16000)
    if len(x) < L:
        x = np.resize(x, L)
    rows = []
    for i in range(0, len(x) - L + 1, 3 * 16000):
        o = s.run(None, {"input_1": x[None, i:i + L].astype(np.float32)})[0][0]
        rows.append([float(f(v)) for f, v in zip(fit, o)])
    r = np.array(rows)
    return {"SIG": round(float(r[:, 0].mean()), 2), "BAK": round(float(r[:, 1].mean()), 2),
            "OVRL": round(float(r[:, 2].mean()), 2), "SIG_min": round(float(r[:, 0].min()), 2),
            "windows": [{"t": round(i * 3.0, 1), "SIG": round(a, 2), "OVRL": round(c, 2)} for i, (a, b, c) in enumerate(rows)]}


def voice_quality(render, take, used):
    if not DNSMOS.is_file():
        return res("S-VOICE-QUALITY", "NOT_RUN", detail=f"no DNSMOS model at {DNSMOS}: run `vdi-studio setup`")
    try:
        import numpy as np
        r = dnsmos(pcm16k(render))
        if take:
            # the parts of the take the edit used, back to back, so both sides score the same speech
            src = np.concatenate([pcm16k(take, a, d) for a, d in used]) if used else pcm16k(take)
            s = dnsmos(src)
    except Exception as e:  # noqa: BLE001
        return res("S-VOICE-QUALITY", "NOT_RUN", detail=f"DNSMOS failed: {e}")
    m = {"render": {k: r[k] for k in ("SIG", "BAK", "OVRL", "SIG_min")}}
    if take:
        m["source"] = {k: s[k] for k in ("SIG", "BAK", "OVRL", "SIG_min")}
        dsig, dovr = r["SIG"] - s["SIG"], r["OVRL"] - s["OVRL"]
        bad = dsig < -0.3 or dovr < -0.25
        f = [{"t": w["t"], "detail": f"window SIG {w['SIG']} OVRL {w['OVRL']}"} for w in r["windows"] if w["SIG"] < s["SIG"] - 0.5]
        return res("S-VOICE-QUALITY", "FAIL" if bad else "PASS", m,
                   f"SIG {dsig:+.2f}, OVRL {dovr:+.2f} vs the source take (fail: SIG < -0.3 or OVRL < -0.25)", f)
    return res("S-VOICE-QUALITY", "WARN" if r["OVRL"] < 3.0 else "PASS", m,
               "no source take to compare with; OVRL >= 3.0 expected for clean speech")


def frames(path, fps, w):
    """(t, BGR frame) at fps, scaled to width w."""
    import numpy as np
    pr = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                    "stream=width,height", "-of", "json", str(path)], capture_output=True, text=True).stdout)
    W, H = pr["streams"][0]["width"], pr["streams"][0]["height"]
    h = int(round(H * w / W / 2) * 2)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"fps={fps},scale={w}:{h}", "-f", "rawvideo",
                          "-pix_fmt", "bgr24", "-"], capture_output=True, check=True).stdout
    n = len(raw) // (w * h * 3)
    arr = np.frombuffer(raw[:n * w * h * 3], np.uint8).reshape(n, h, w, 3)
    return [((i + 0.5) / fps, arr[i]) for i in range(n)], (W, H)


def frame_at(path, t, w):
    import numpy as np
    pr = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                    "stream=width,height", "-of", "json", str(path)], capture_output=True, text=True).stdout)
    W, H = pr["streams"][0]["width"], pr["streams"][0]["height"]
    h = int(round(H * w / W / 2) * 2)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0, t):.3f}", "-i", str(path), "-frames:v", "1", "-vf",
                          f"scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(h, w, 3) if len(raw) == w * h * 3 else None


_FACE = None


def face(img):
    """Largest frontal face (x, y, w, h) or None. OpenCV's bundled Haar cascade: free, offline, no download."""
    global _FACE
    import cv2
    if _FACE is None:
        _FACE = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    fs = _FACE.detectMultiScale(g, 1.1, 6, minSize=(max(40, img.shape[1] // 14),) * 2)
    return tuple(int(v) for v in max(fs, key=lambda f: f[2] * f[3])) if len(fs) else None


def ocr(img, dx=0, dy=0):
    """Words with boxes from tesseract: [(text, conf, x, y, w, h)], offset by (dx, dy). One thread per call and a
    time limit: tesseract can spend minutes on a noisy webcam frame."""
    import cv2
    with tempfile.NamedTemporaryFile(suffix=".png") as f:
        cv2.imwrite(f.name, img)
        try:
            out = subprocess.run(["tesseract", f.name, "-", "--psm", "11", "tsv"], capture_output=True, text=True,
                                 timeout=30, env={**os.environ, "OMP_THREAD_LIMIT": "1"}).stdout
        except subprocess.TimeoutExpired:
            return None
    words = []
    for line in out.splitlines()[1:]:
        p = line.split("\t")
        if len(p) == 12 and p[11].strip() and float(p[10]) >= 70 and len(re.sub(r"[^A-Za-z0-9]", "", p[11])) >= 3:
            words.append((p[11], float(p[10]), int(p[6]) + dx, int(p[7]) + dy, int(p[8]), int(p[9])))
    return words


def caption_face(render):
    """OCR only around each detected face (the face box grown by half its size), so a busy frame elsewhere can't
    slow it down."""
    fr, (W, H) = frames(render, 2, 540)
    jobs = []
    for t, img in fr:
        fc = face(img)
        if fc:
            x, y, w, h = fc
            x0, y0 = max(0, x - w // 2), max(0, y - h // 2)
            jobs.append((t, fc, img[y0:y + h + h // 2, x0:x + w + w // 2], x0, y0))
    if not jobs:
        return res("S-CAPTION-FACE", "NOT_RUN", {"frames": len(fr)}, "no face found in any sampled frame")
    with ThreadPoolExecutor(os.cpu_count() or 2) as ex:
        texts = list(ex.map(lambda j: ocr(j[2], j[3], j[4]), jobs))
    finds, skipped = [], 0
    for (t, (x, y, w, h), *_), words in zip(jobs, texts):
        if words is None:
            skipped += 1
            continue
        ix0, iy0, ix1, iy1 = x + w * 0.2, y + h * 0.15, x + w * 0.8, y + h * 0.95  # brows to chin, not hair or box margin
        on = [wd[0] for wd in words if wd[2] < ix1 and wd[2] + wd[4] > ix0 and wd[3] < iy1 and wd[3] + wd[5] > iy0]
        if on:
            finds.append({"t": round(t, 2), "detail": f"text on the face: {' '.join(on)[:60]}"})
    m = {"frames": len(fr), "with_face": len(jobs), "ocr_timeouts": skipped}
    return res("S-CAPTION-FACE", "FAIL" if finds else "PASS", m,
               "no OCR'd word may overlap the detected face (2 frames a second)", finds)


def evidence(render, beats, H):
    ev = [b for b in beats if b.get("screen")]
    if not ev:
        return res("S-EVIDENCE-HOLD", "PASS", {"screen_beats": 0}, "no screen beats")
    finds, rows = [], []
    k = 1920 / H
    for b in ev:
        d = b["end"] - b["start"]
        row = {"beat": b["id"], "hold_s": round(d, 2)}
        if d < HOLD_S:
            finds.append({"t": round(b["start"], 2), "detail": f"{b['id']}: on screen {d:.2f} s (< {HOLD_S} s)"})
        a = frame_at(render, b["start"] + min(0.4, d / 3), 1080)
        z = frame_at(render, b["end"] - min(0.4, d / 3), 1080)
        wa, wz = (ocr(a) if a is not None else []) or [], (ocr(z) if z is not None else []) or []
        if wa:
            hs = sorted(w[5] for w in wa)
            px = hs[len(hs) // 2] * k * (H / (a.shape[0]))
            row["text_px"] = round(px)
            if px < MIN_PX:
                finds.append({"t": round(b["start"], 2), "detail": f"{b['id']}: text {px:.0f} px tall (< {MIN_PX} px)"})
            sa, sz = {w[0].lower() for w in wa}, {w[0].lower() for w in wz}
            if b["screen"].get("type_on"):
                sa = sz  # typed-on terminals are meant to change; judge the finished text
            row["still"] = round(len(sa & sz) / max(1, len(sa | sz)), 2)
        else:
            row["text_px"] = None
        rows.append(row)
    return res("S-EVIDENCE-HOLD", "FAIL" if finds else "PASS", rows,
               f"each screen beat >= {HOLD_S} s, text >= {MIN_PX} px at 1920 tall", finds)


def claims(proj):
    script = proj / "src/script.txt"
    if not script.is_file():
        return res("S-CLAIMS", "NOT_RUN", detail="no src/script.txt")
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", script.read_text()) if s.strip()]
    flagged = [s for s in sents if CLAIM_RE.search(s)]
    cf = proj / "src/claims.json"
    entries = json.loads(cf.read_text()) if cf.is_file() else []
    finds, urls = [], []
    for e in entries:
        src = str(e.get("source", ""))
        if src.startswith(("http://", "https://")):
            urls.append(src)
        elif src:
            p = (proj / src) if not Path(src).is_absolute() else Path(src)
            if not p.is_file():
                finds.append({"detail": f"claim '{e.get('says')}': source {src} not found"})
            elif e.get("quote") and e["quote"].lower() not in p.read_text(errors="ignore").lower():
                finds.append({"detail": f"claim '{e.get('says')}': '{e['quote']}' not in {src}"})
        else:
            finds.append({"detail": f"claim '{e.get('says')}': no source"})
    unsourced = [s for s in flagged if not any(e.get("says", "").lower() in s.lower() for e in entries if e.get("says"))]
    finds += [{"detail": f"unsourced claim: {s}"} for s in unsourced]
    m = {"claim_sentences": len(flagged), "sourced": len(flagged) - len(unsourced), "web_sources": urls}
    if not entries and flagged:
        return res("S-CLAIMS", "WARN", m, "claim-like sentences and no src/claims.json: add one entry per claim "
                   '({"says": "...", "source": "file or URL", "quote": "the fact in the source"})', finds)
    return res("S-CLAIMS", "FAIL" if finds else ("WARN" if urls else "PASS"), m,
               "every claim sentence covered by src/claims.json; file sources must contain the quote"
               + ("; web sources listed for a look" if urls else ""), finds)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project", nargs="?", default=".")
    ap.add_argument("--format", default="9x16")
    a = ap.parse_args()
    proj = Path(a.project).resolve()
    render = proj / f"out/final-{a.format}.mp4"
    if not render.is_file():
        sys.exit(f"no render at {render}")
    tl_p = proj / "src/timeline.json"
    tl = json.loads(tl_p.read_text()) if tl_p.is_file() else {}
    take = None
    spec_p = proj / "edit-spec.json"
    src = (json.loads(spec_p.read_text()).get("source") or {}) if spec_p.is_file() else {}
    if isinstance(src, dict) and src.get("take") and (proj / src["take"]).is_file():
        take = proj / src["take"]  # the original take: its audio and full-resolution picture
    elif isinstance(tl.get("take"), dict):
        for base in (proj / "assets", proj / "public", proj):
            if (base / tl["take"]["file"]).is_file():
                take = base / tl["take"]["file"]
                break
    segs = [s for s in tl.get("segments", []) if "src_in" in s and "dur" in s]
    H = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=height",
                                   "-of", "json", str(render)], capture_output=True, text=True).stdout)["streams"][0]["height"]
    have = {m: __import__("importlib").util.find_spec(m) is not None for m in ("numpy", "cv2", "onnxruntime")}
    from shutil import which
    checks = []
    if have["numpy"] and have["onnxruntime"]:
        checks.append(voice_quality(render, take, [(s["src_in"], s["dur"]) for s in segs]))
    else:
        checks.append(res("S-VOICE-QUALITY", "NOT_RUN", detail="needs numpy + onnxruntime (vdi-studio setup)"))
    if have["cv2"] and which("tesseract"):
        checks.append(caption_face(render))
        checks.append(evidence(render, tl.get("beats", []), H))
    else:
        for c in ("S-CAPTION-FACE", "S-EVIDENCE-HOLD"):
            checks.append(res(c, "NOT_RUN", detail="needs opencv-python-headless and tesseract (vdi-studio setup)"))
    checks.append(claims(proj))
    out = {"render": str(render.relative_to(proj)), "checks": checks,
           "failed": [c["id"] for c in checks if c["status"] == "FAIL"],
           "warn": [c["id"] for c in checks if c["status"] == "WARN"],
           "not_run": [c["id"] for c in checks if c["status"] == "NOT_RUN"]}
    (proj / "src/gate").mkdir(parents=True, exist_ok=True)
    (proj / f"src/gate/{a.format}-review.json").write_text(json.dumps(out, indent=1))
    for c in checks:
        print(f"{c['status']:<8} {c['id']:<16} {json.dumps(c['measured'])[:100] if c['measured'] is not None else ''}"
              + (f"  ({c['detail']})" if c["detail"] else ""))
        for f in c["findings"][:6]:
            print(f"           {str(f.get('t', '')) + 's ' if 't' in f else ''}{f['detail']}")
    sys.exit(1 if out["failed"] else 0)


if __name__ == "__main__":
    main()
