#!/usr/bin/env python3
"""The VDI release gate on a render, with the manifest written for you from the project.

  vdi-studio release [project] [--format 9x16] [--skip-asr] [--manifest-only]

`vdi release` needs a manifest that declares what the video should say and show. This builds it from what the
project already knows, so nobody types it:
  script_text          src/script.txt
  proper_nouns         edit-spec.json source.vocab (comma separated)
  accepted_deviations  src/vdi-accepted.txt ("said => scripted" per line)
  source_audio         edit-spec.json source.take (talking-head) or every audio file in assets/imported/
  caption_band_px      edit-spec.json captions top_y / split_top_y and font size (at 1920 tall)
  evidence_beats       each screen beat in src/timeline.json: its time window and the line that must be readable
                       (the screen's "evidence" text in edit-spec.json, else the last line of a terminal screen)
Then it runs `vdi release` on out/final-<format>.mp4 and saves src/gate/<format>-manifest.json and
src/gate/<format>-release.json (VDI's report plus the render's sha256, so ship.py can prove it ran on the exact file).

The release gate runs two Whisper models (small.en + medium.en, ~2 GB the first time) and OCR: 5-10 minutes for a
45 s short on a laptop. Exit: 0 PASS, 1 FAIL, 2 could not run.
"""
import argparse, glob, hashlib, json, os, shutil, subprocess, sys
from pathlib import Path

_RT = Path(__file__).resolve().parent.parent / "runtime/venv/bin"
os.environ["PATH"] = os.pathsep.join([str(_RT), str(Path.home() / ".local/bin"), os.environ.get("PATH", "")])


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def manifest(proj, fmt):
    spec = json.loads((proj / "edit-spec.json").read_text())
    tl = json.loads((proj / "src/timeline.json").read_text()) if (proj / "src/timeline.json").is_file() else {}
    script = (proj / "src/script.txt").read_text().strip() if (proj / "src/script.txt").is_file() else ""
    src = spec.get("source") or {}
    vocab = [v.strip() for v in str(src.get("vocab", "")).split(",") if v.strip()]
    acc = []
    if (proj / "src/vdi-accepted.txt").is_file():
        for line in (proj / "src/vdi-accepted.txt").read_text().splitlines():
            if "=>" in line and not line.lstrip().startswith("#"):
                said, scripted = (x.strip() for x in line.split("=>", 1))
                acc.append({"spoken": said, "script": scripted, "note": "src/vdi-accepted.txt (owner-accepted)"})
    audio = []
    if src.get("take") and (proj / src["take"]).is_file():
        audio.append({"path": str(proj / src["take"]), "label": "take", "kind": "camera"})
    else:
        for f in sorted(glob.glob(str(proj / "assets/imported/*"))):
            if Path(f).suffix.lower() in (".wav", ".mp3", ".m4a", ".aac", ".flac", ".mov", ".mp4"):
                audio.append({"path": f, "label": Path(f).name, "kind": "voice"})
    cap = spec.get("captions", {})
    font = cap.get("font_px", 78) * 1920 / 1080 if fmt != "9x16" else cap.get("font_px", 78)
    tops = [cap.get("top_y", 0.63)] + ([cap["split_top_y"]] if "split_top_y" in cap else [])
    band = [int(min(tops) * 1920) - 10, int(max(tops) * 1920 + 2.4 * font) + 10]
    spec_beats = {b.get("id"): b for b in spec.get("beats", []) if isinstance(b, dict)}
    ev = []
    for b in tl.get("beats", []):
        scr = b.get("screen") or {}
        text = (spec_beats.get(b.get("id"), {}).get("screen") or {}).get("evidence") or scr.get("evidence")
        if not text and scr.get("kind") == "terminal":
            text = next((ln.strip() for ln in reversed(scr.get("lines", [])) if ln.strip()), None)
        if text:
            ev.append({"id": b["id"], "t0": round(b["start"], 3), "t1": round(b["end"], 3), "text": text,
                       "run_id": scr.get("run_id"), "source_label": scr.get("source_label"), "claim": scr.get("claim")})
    return {"id": f"{proj.name}-{fmt}", "platform": ",".join(spec.get("platforms", [])), "script_text": script,
            "proper_nouns": vocab, "accepted_deviations": acc, "caption_band_px": band, "source_audio": audio,
            "evidence_beats": ev, "note": "written by vdi-studio release from the project files"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project", nargs="?", default=".")
    ap.add_argument("--format", action="append", help="only this format (repeatable)")
    ap.add_argument("--skip-asr", action="store_true", help="skip the two Whisper models (script and caption checks)")
    ap.add_argument("--manifest-only", action="store_true", help="write the manifest and stop")
    a = ap.parse_args()
    proj = Path(a.project).resolve()
    spec = json.loads((proj / "edit-spec.json").read_text())
    (proj / "src/gate").mkdir(parents=True, exist_ok=True)
    worst = 0
    for fmt in a.format or spec.get("formats", ["9x16"]):
        render = proj / f"out/final-{fmt}.mp4"
        if not render.is_file():
            print(f"[{fmt}] no render: run `vdi-studio render` first"); worst = 2; continue
        m = manifest(proj, fmt)
        mp = proj / f"src/gate/{fmt}-manifest.json"
        mp.write_text(json.dumps(m, indent=1))
        print(f"[{fmt}] manifest: {mp.relative_to(proj)} ({len(m['evidence_beats'])} evidence beats, "
              f"{len(m['source_audio'])} source files, {len(m['accepted_deviations'])} accepted deviations)")
        if a.manifest_only:
            continue
        if not shutil.which("vdi"):
            sys.exit("vdi not found: run `vdi-studio setup`")
        out = proj / "assets/scratch/release" / fmt
        out.mkdir(parents=True, exist_ok=True)
        cmd = ["vdi", "release", str(render), "--manifest", str(mp), "--out", str(out)] + (["--skip-asr"] if a.skip_asr else [])
        print(f"[{fmt}] vdi release (two ASR models + OCR; minutes, cached per file) ...", flush=True)
        r = subprocess.run(cmd)
        rep_p = out / f"{m['id']}.gate.json"
        if r.returncode not in (0, 1) or not rep_p.is_file():
            worst = max(worst, 2); continue
        rep = json.loads(rep_p.read_text())
        rep["studio"] = {"sha256": sha256(render), "render": str(render.relative_to(proj)), "skip_asr": a.skip_asr}
        (proj / f"src/gate/{fmt}-release.json").write_text(json.dumps(rep, indent=1, default=float))
        shutil.copy(out / f"{m['id']}.gate.md", proj / f"src/gate/{fmt}-release.md")
        print(f"[{fmt}] release gate: {rep['verdict']}   report: src/gate/{fmt}-release.md")
        for c in rep["checks"]:
            if c["status"] == "FAIL":
                print(f"      FAIL {c.get('check')}: {c.get('measured')}")
        worst = max(worst, 0 if rep["verdict"] == "PASS" else 1)
    sys.exit(worst)


if __name__ == "__main__":
    main()
