#!/usr/bin/env python3
"""The quality gate: run VDI on every rendered format of a project, the way the workflow expects.

  vdi-studio gate [project] [--format 9x16] [--platform youtube-shorts] [--no-asr]

For each format in edit-spec.json it checks out/final-<format>.mp4 against the first platform in the spec's
"platforms" list that takes that shape (9x16: youtube-shorts, tiktok, instagram-reels; 16x9: youtube-long;
x and linkedin take either). If the project has src/script.txt it also transcribes the render
(bin/transcribe.py) so VDI can compare what is said with the script.
Accepted wording differences go in src/vdi-accepted.txt, one per line: said words => scripted words

Writes src/gate/<format>.txt (the readable report) and src/gate/<format>.json (VDI's report plus the render's sha256,
so ship.py can prove the gate ran on the exact file it exports). src/gate/ is plain text, so v2 keeps every version's
result in its history. Transcripts of the render are cached in assets/scratch/gate/ (never saved).
Exit: 0 all formats pass, 1 something failed, 2 a check couldn't run (missing tool or render).
"""
import argparse, hashlib, json, os, shutil, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path

# Use the toolchain from setup.sh (runtime/venv in this repo) when it exists, plus v2's default install dir.
_RT = Path(__file__).resolve().parent.parent / "runtime/venv/bin"
os.environ["PATH"] = os.pathsep.join([str(_RT), str(Path.home() / ".local/bin"), os.environ.get("PATH", "")])
PY = str(_RT / "python3") if (_RT / "python3").exists() else sys.executable

SHAPE = {"youtube-shorts": "9x16", "tiktok": "9x16", "instagram-reels": "9x16", "youtube-long": "16x9"}
DEFAULT = {"9x16": "youtube-shorts", "16x9": "youtube-long", "1x1": "linkedin", "4x5": "linkedin"}


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def platform_for(fmt, platforms):
    """The first platform in the spec made for this shape; else the house default for the shape.
    (VDI's x and linkedin profiles expect 1080x1920, so they only gate vertical renders.)"""
    for p in platforms:
        if SHAPE.get(p, "9x16") == fmt:
            return p
    return DEFAULT.get(fmt, "youtube-shorts")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--format", action="append", help="only this format (repeatable)")
    ap.add_argument("--platform", help="check against this platform instead of the spec's")
    ap.add_argument("--no-asr", action="store_true", help="skip transcribing the render (script diff shows NOT_RUN)")
    a = ap.parse_args()
    proj = Path(a.project).resolve()
    if not shutil.which("vdi"):
        sys.exit("vdi not found. Run `vdi-studio setup` once (or: pip install git+https://github.com/ASV-Labs/vdi)")
    spec = json.loads((proj / "edit-spec.json").read_text())
    formats = a.format or spec.get("formats", ["9x16"])
    script = proj / "src/script.txt"
    accepted = proj / "src/vdi-accepted.txt"
    worst = 0
    (proj / "src/gate").mkdir(exist_ok=True)
    cache = proj / "assets/scratch/gate"
    cache.mkdir(parents=True, exist_ok=True)
    for fmt in formats:
        render = proj / f"out/final-{fmt}.mp4"
        if not render.is_file():
            print(f"[{fmt}] no render at {render.relative_to(proj)}: run bash scripts/render.sh first")
            worst = max(worst, 2); continue
        digest = sha256(render)
        plat = a.platform or platform_for(fmt, spec.get("platforms", []))
        raw = cache / f"vdi-{fmt}.json"
        cmd = ["vdi", "check", str(render), "--platform", plat, "--json", "--out", str(raw)]
        if script.is_file():
            tr = cache / f"transcript-{fmt}.json"
            stamp = cache / f"transcript-{fmt}.sha256"
            if not a.no_asr and not (tr.is_file() and stamp.is_file() and stamp.read_text().strip() == digest):
                vocab = spec.get("source", {}).get("vocab", "")
                r = subprocess.run([PY, str(Path(__file__).with_name("transcribe.py")), str(render), str(tr), "--vocab", vocab],
                                   capture_output=True, text=True)
                if r.returncode == 0:
                    stamp.write_text(digest + "\n")
                else:
                    print(f"[{fmt}] transcription skipped: {r.stderr.strip().splitlines()[-1] if r.stderr.strip() else 'failed'}")
            if tr.is_file() and stamp.is_file() and stamp.read_text().strip() == digest:
                cmd += ["--transcript", str(tr), "--script", str(script)]
                if accepted.is_file():
                    cmd += ["--accepted", str(accepted)]
        print(f"[{fmt}] vdi check {render.relative_to(proj)} --platform {plat} ...", flush=True)
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode not in (0, 1) or not raw.is_file():
            print(r.stdout[-2000:], r.stderr[-2000:]); worst = max(worst, 2); continue
        rep = json.loads(raw.read_text())
        rep["gate"] = {"sha256": digest, "render": str(render.relative_to(proj)), "format": fmt, "platform": plat,
                       "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        (proj / f"src/gate/{fmt}.json").write_text(json.dumps(rep, indent=1))
        lines =[f"{c['status']:<8} {c['id']:<15} measured={json.dumps(c['measured'], ensure_ascii=False)[:90]}  threshold={c['threshold']}"
                 + (f"  ({c['note']})" if c.get("note") else "") + "".join(
                     f"\n           {f['t']:>7.2f}s {f['detail']}" if isinstance(f.get("t"), (int, float)) else f"\n           {f['detail']}"
                     for f in c["findings"][:8]) for c in rep["checks"]]
        (proj / f"src/gate/{fmt}.txt").write_text(f"vdi check {render.name} --platform {plat}\n\n" + "\n".join(lines)
                                                  + f"\n\nVERDICT: {rep['verdict']}\n")
        fails = rep.get("failed", [])
        status = "PASS" if not fails else "FAIL " + ", ".join(fails)
        nr = [c["id"] for c in rep["checks"] if c["status"] == "NOT_RUN"]
        print(f"[{fmt}] {status}" + (f"   (not run: {', '.join(nr)})" if nr else "") + f"   report: src/gate/{fmt}.txt")
        for c in rep["checks"]:
            if c["status"] == "FAIL":
                for f in c["findings"][:6]:
                    t = f"{f['t']:.2f}s " if isinstance(f.get("t"), (int, float)) else ""
                    print(f"      {c['id']}: {t}{f['detail']}")
        worst = max(worst, 1 if fails else 0)
    sys.exit(worst)


if __name__ == "__main__":
    main()
