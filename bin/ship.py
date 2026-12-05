#!/usr/bin/env python3
"""Ship a saved, gated version: export one delivery file per format into <workspace>/finals/ with ship notes.

  vdi-studio ship [project] [--accept G-JOIN-LEVEL --accept ...] [--reason "why the accepted fails are OK"]

Refuses unless:
  - every change is saved in v2 (the shipped file must be a version you can restore),
  - src/gate/<format>.json exists for the exact render (same sha256) and every failed check is passed with --accept.
Each export is re-encoded to the house delivery master (VDI house_master): H.264 High, yuv420p, BT.709 TV range,
constant frame rate, closed GOP of fps/2, AAC-LC 48 kHz stereo 192 kb/s, faststart. Loudness is re-measured after.
Writes <workspace>/finals/<slug>_v<N>_<format>_<dur>s.mp4 (never overwrites) and <slug>_v<N>_ship.md, and adds a
row to the project's brief.md changelog.
"""
import argparse, hashlib, json, os, re, subprocess, sys
from datetime import date
from pathlib import Path

# Use the toolchain from setup.sh (runtime/venv in this repo) when it exists, plus v2's default install dir.
_RT = Path(__file__).resolve().parent.parent / "runtime/venv/bin"
os.environ["PATH"] = os.pathsep.join([str(_RT), str(Path.home() / ".local/bin"), os.environ.get("PATH", "")])
PY = str(_RT / "python3") if (_RT / "python3").exists() else sys.executable

SHAPE = {"youtube-shorts": "9x16", "tiktok": "9x16", "instagram-reels": "9x16", "youtube-long": "16x9"}


def sh(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def loudness(p):
    err = sh(["ffmpeg", "-hide_banner", "-nostats", "-i", str(p), "-af", "ebur128=peak=true", "-f", "null", "-"]).stderr
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", err)[-1]), float(re.findall(r"Peak:\s+(-?[\d.]+) dBFS", err)[-1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--accept", action="append", default=[], help="a VDI check id that failed and is OK to ship (repeatable)")
    ap.add_argument("--reason", default="", help="why the accepted failures are OK; goes in the ship notes")
    a = ap.parse_args()
    proj = Path(a.project).resolve()
    # <workspace>/projects/<project> -> <workspace>/finals; a project anywhere else ships into <its parent>/finals
    ws = Path(os.environ["VDI_STUDIO_WORKSPACE"]).resolve() if os.environ.get("VDI_STUDIO_WORKSPACE") else (
        proj.parent.parent if proj.parent.name == "projects" else proj.parent)
    spec = json.loads((proj / "edit-spec.json").read_text())
    slug = re.sub(r"^\d{4}-\d{2}-\d{2}_", "", proj.name)

    # 1. saved in v2?
    st = sh(["git", "status", "--porcelain"], cwd=proj).stdout.strip()
    log = sh(["v2", "log"], cwd=proj)
    m = re.search(r"^v(\d+)\s", log.stdout, re.M)
    if log.returncode != 0 or not m:
        sys.exit("no saved version yet: render, gate, then `v2 save ...` before shipping")
    if st:
        sys.exit("unsaved changes in the project (run `v2 save ...` first, so the shipped file is a version):\n" + st)
    ver = int(m.group(1))

    # 2. gated, on these exact files?
    rows, problems = [], []
    for fmt in spec.get("formats", ["9x16"]):
        render = proj / f"out/final-{fmt}.mp4"
        gate = proj / f"src/gate/{fmt}.json"
        if not render.is_file():
            problems.append(f"{fmt}: no render at out/final-{fmt}.mp4"); continue
        if not gate.is_file():
            problems.append(f"{fmt}: no gate report; run vdi-studio gate {proj}"); continue
        rep = json.loads(gate.read_text())
        if rep["gate"]["sha256"] != sha256(render):
            problems.append(f"{fmt}: the gate ran on an older render; run the gate again"); continue
        unaccepted = [c for c in rep.get("failed", []) if c not in a.accept]
        if unaccepted:
            problems.append(f"{fmt}: failed {', '.join(unaccepted)} (fix and re-render, or ship with --accept <id> --reason \"...\")"); continue
        rows.append((fmt, render, rep))
    if problems:
        sys.exit("not shipping:\n  " + "\n  ".join(problems))
    if a.accept and not a.reason:
        sys.exit("--accept needs --reason \"why it's OK\" (it goes in the ship notes)")

    # 3. export
    finals = ws / "finals"
    finals.mkdir(parents=True, exist_ok=True)
    notes = finals / f"{slug}_v{ver}_ship.md"
    out_rows = []
    for fmt, render, rep in rows:
        dur = rep["duration_s"]
        fps = round(rep["fps"])
        dst = finals / f"{slug}_v{ver}_{fmt}_{round(dur)}s.mp4"
        if dst.exists():
            sys.exit(f"{dst.name} already exists; renders are never overwritten. Save a new version first.")
        cmd = ["ffmpeg", "-v", "error", "-i", str(render), "-map", "0:v:0", "-map", "0:a:0",
               "-vf", "scale=in_range=auto:out_range=tv:out_color_matrix=bt709,format=yuv420p",
               "-c:v", "libx264", "-profile:v", "high", "-preset", "slow", "-crf", "17", "-r", str(fps), "-fps_mode", "cfr",
               "-g", str(max(1, fps // 2)), "-flags", "+cgop", "-bf", "2",
               "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
               "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(dst)]
        r = sh(cmd)
        if r.returncode != 0:
            sys.exit(f"export failed for {fmt}:\n{r.stderr[-1500:]}")
        lufs, tp = loudness(dst)
        warn = []
        if abs(lufs + 14) > 0.5:
            warn.append(f"loudness {lufs} LUFS after encode")
        if tp > -1.0:
            warn.append(f"true peak {tp} dBTP after encode")
        out_rows.append((fmt, dst, rep, dur, lufs, tp, warn))
        print(f"{fmt}: {dst.relative_to(ws)}  {dur:.1f} s  {lufs:.1f} LUFS  {tp:.1f} dBTP" + (f"  WARN {'; '.join(warn)}" if warn else ""))

    # 4. ship notes, per platform
    lines = [f"# Ship notes: {spec.get('title', slug)} (v{ver})", "",
             f"Shipped {date.today().isoformat()} from `{proj.name}`, v2 version v{ver} (`v2 restore v{ver}` brings it back).", "",
             "| Format | File | Length | Loudness | sha256 |", "|---|---|---|---|---|"]
    for fmt, dst, rep, dur, lufs, tp, warn in out_rows:
        lines.append(f"| {fmt} | `{dst.name}` | {dur:.1f} s | {lufs:.1f} LUFS / {tp:.1f} dBTP | `{sha256(dst)[:16]}` |")
    lines += ["", "## Where each file goes", "", "| Platform | File | Length ceiling | Before posting |", "|---|---|---|---|"]
    by_fmt = {r[0]: r for r in out_rows}
    for plat in spec.get("platforms", []):
        want = SHAPE.get(plat)
        pick = by_fmt.get(want) if want else (by_fmt.get("16x9") or by_fmt.get("9x16") or next(iter(by_fmt.values()), None))
        if not pick:
            lines.append(f"| {plat} | none: no {want} render (add \"{want}\" to formats) | | |"); continue
        info = json.loads(sh(["vdi", "platform", plat]).stdout or "{}")
        ceil = (info.get("max_duration_s") or {}).get("value")
        ok = "" if ceil is None else (f"{ceil} s, OK" if pick[3] <= ceil else f"**{ceil} s: TOO LONG ({pick[3]:.0f} s)**")
        todo = "; ".join(info.get("disclosures") or []) or "title, description, captions file if wanted"
        lines.append(f"| {info.get('name', plat)} | `{pick[1].name}` | {ok or 'n/a'} | {todo} |")
    lines += ["", "## Gate", ""]
    for fmt, dst, rep, *_ in out_rows:
        failed = rep.get("failed", [])
        lines.append(f"- {fmt}: VDI quick gate vs {rep['gate']['platform']}: **{rep['verdict']}**"
                     + (f", accepted: {', '.join(failed)} ({a.reason})" if failed else ""))
    # What's left for people: only what no measurement can stand in for, plus the specific spots the checks flagged.
    todo = []
    for fmt, dst, rep, *_ in out_rows:
        rel_p = proj / f"src/gate/{fmt}-release.json"
        rel = json.loads(rel_p.read_text()) if rel_p.is_file() else None
        if rel and rel.get("studio", {}).get("sha256") == rep["gate"]["sha256"] and not rel["studio"].get("skip_asr"):
            lines.append(f"- {fmt}: VDI release gate (manifest written by `vdi-studio release`): **{rel['verdict']}**"
                         + ("" if rel["verdict"] == "PASS" else ", see src/gate/" + rel_p.name.replace(".json", ".md")))
            if rel["verdict"] != "PASS":
                todo.append(f"**RELEASE-GATE ({fmt})**: fix or justify each FAIL in src/gate/{fmt}-release.md: "
                            + "; ".join(c.get("check", "") for c in rel["checks"] if c["status"] == "FAIL"))
        else:
            todo.append(f"**RELEASE-GATE ({fmt})**: run `vdi-studio release` on this render (5-10 min; writes the manifest for you)")
        for d in (rep.get("asr") or {}).get("disputed", []):
            todo.append(f"**LISTEN ({fmt}) {d['t']:.2f} s**: whisper heard {d['whisper']!r}, parakeet {d['parakeet']!r}"
                        + (f", script says {d['script']!r}" if "script" in d else ""))
        if (rep.get("asr") or {}).get("single_model"):
            todo.append(f"**LISTEN ({fmt})**: only one speech model ran; listen to the whole file against the script")
        for c in rep.get("checks", []):  # VDI quick-gate warnings (e.g. cuts the face detector couldn't measure)
            if c["status"] == "WARN" and not c["id"].startswith("S-"):
                where = "; ".join(f.get("detail", "") for f in c.get("findings", [])[:4])
                todo.append(f"**{c['id']} ({fmt}, WARN)**: {c.get('note') or ''}" + (f" ({where})" if where else ""))
        for c in (rep.get("review") or {}).get("checks", []):
            if c["status"] in ("WARN", "NOT_RUN"):
                where = "; ".join(f.get("detail", "") for f in c["findings"][:4])
                todo.append(f"**{c['id']} ({fmt}, {c['status']})**: {c['detail'] or ''}" + (f" ({where})" if where else ""))
    todo += ["**FACE**: no plastic skin or halo, by eye on a phone (the pipeline applies no face filter; a camera might)",
             "**INDEPENDENT-REVIEW**: a person or agent that did not make the edit says READY",
             "**OWNER**: the owner approves this exact file"]
    lines += ["", "## Still by people", ""] + [f"- [ ] {t}" for t in dict.fromkeys(todo)]
    notes.write_text("\n".join(lines) + "\n")
    print(f"notes: {notes.relative_to(ws)}")

    # 5. changelog row in brief.md
    brief = proj / "brief.md"
    if brief.is_file():
        files = ", ".join(f"`{r[1].name}`" for r in out_rows)
        failed = sorted({c for r in out_rows for c in r[2].get("failed", [])})
        gate_txt = "pass" if not failed else f"accepted {', '.join(failed)}"
        with brief.open("a") as f:
            f.write(f"| {date.today().isoformat()} | ship.py | v{ver} | shipped {', '.join(r[0] for r in out_rows)} | {gate_txt} | {files} |\n")


if __name__ == "__main__":
    main()
