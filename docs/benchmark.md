# Benchmark: v2 vs Remotion, and what the gate adds

Three tests run in December 2026 that decided this repo's stack. Same briefs through different pipelines, measured,
then a real talking-head short re-cut and gated. Numbers are from those runs; the footage itself is private and not in
this repo (the talking-head template's example take is a synthetic stand-in).

**Result:** v2 as the project and version layer, always. Remotion as the renderer for anything with designed text,
motion or graphics. Small Python/ffmpeg scripts for audio, cutting and generated assets. VDI after every render.

## Test 01: one 10 s motion piece, two renderers

A 10 s title sequence over a background plate with a score: built once as Python + ffmpeg inside a v2 project, and
again in Remotion 4.0.548 from the same assets.

| | v2 project, Python + ffmpeg | Remotion 4.0.548 |
|---|---|---|
| Output | 1280x720, 24 fps, 10.00 s | 1280x720, 24 fps, 10.005 s |
| File size | 9.0 MB | 14.6 MB (same CRF 16; encoder settings differ) |
| Loudness | -15.6 LUFS, -1.3 dBFS peak | identical mix |
| Picture match | reference | SSIM 0.96; differences are only the title text |
| Render time | n/a | 21 s on a 4-core Linux box, plus 22 s one-time npm install |
| Code size | 256 lines Python (titles + score + assembly) | ~60 lines TSX (titles + assembly; score reused) |

**Takeaway:** they aren't competitors at the same layer. Remotion is the better render and edit layer once a video has
animated text or graphics; v2 is the better versioning and review layer. So test Remotion *inside* a v2 project.

## Test 02: three edit rounds, Remotion in v2 vs ffmpeg in v2

Two v2 projects starting from test 01's video, one rendering with Remotion, the other with Python + ffmpeg. Each got
the same three requests, rendered and saved after each:

1. "Fade the titles in and out instead of hard cuts"
2. "Make the titles slide up slightly as they appear, and add a thin glowing line under the logo"
3. "Make the music 20% quieter and hold on the logo for one more second at the end"

| | Remotion in v2 | Python + ffmpeg in v2 |
|---|---|---|
| Edit 1, fades: code changed | 1 line in 1 file | 14 lines in 1 file |
| Edit 2, rise + underline | 24 lines in 1 file | 83 lines in 2 files (Pillow card, `geq` mask, rewritten filter graph) |
| Edit 3, quieter music + 1 s hold | 26 lines, plus 2 fix rounds | 24 lines in 3 files |
| Bugs found on review | 2: held frame showed the wrong shot; music dipped and restarted at 0:10 | 0 |
| Render time per version | 21 to 23 s, flat | 8 s, then 24 to 27 s after edit 2 (per-pixel mask) |
| Versions saved | 6 (2 were fixes) | 4 |
| `v2 save` | about 0.1 s | about 0.1 s |
| `v2 restore` | 0.2 s, byte-identical | not tested |
| v2 store after the test | 101 MB | 52 MB |

- **Remotion wins on visual edits.** Fades, motion and an animated line were small, readable React changes. The same
  in ffmpeg meant filter-graph strings, a Pillow card per graphic and a per-pixel mask: 3 to 6 times more code, and
  much harder for the next agent to change safely.
- **Remotion has blind spots around media it didn't make.** Holding the last frame took a second try (`<Freeze>`
  inside a `<Sequence>` points at the wrong frame), and a fixed-length music file can't be extended cleanly. The fix
  was to generate the score in a Python script. ffmpeg got edit 3 right first time.
- **v2 earned its place in both.** Each request became a version with its prompt, what changed and when, and the
  render. The two Remotion bugs showed up as clear "fix" versions instead of silently overwritten files. The cost is
  disk: every render is kept.

## Test 03: a real talking-head short, re-cut and gated

A 66 s raw webcam take (1620x1080, one presenter, one room) of a 40 to 50 s vertical short. The baseline was the
existing hand edit (52.5 s, made with ffmpeg, no script). The re-cut used what became the talking-head template:
`edit-spec.json` lists the sentences to keep, `build.py` matches them to a faster-whisper transcript, cuts pauses,
crossfades joins and sets loudness, and Remotion draws captions, screens and cards. Each round was rendered, run
through `vdi check --platform youtube-shorts` and saved with `v2 save`.

| Version | Request | Code changed | VDI result |
|---|---|---|---|
| Baseline (hand edit) | | no script | **FAIL 4**: black panel, 13 ms of digital silence at the end, room-tone steps at 2 joins, 20 to 26 px text |
| v1 | Build it: cut from the raw take, captions, screens, name card, end card | 246 py + 152 tsx + spec | **FAIL 7**: loudness -14.9, black half-frame, 6-frame "shots" (screen fades), tail 0.37 s, room-tone steps, text in the platform UI zone, 19 to 26 px text |
| v2 | "Keep me on screen under the product shots, hard cuts" | 56 lines, 8 files | **FAIL 6**: black and flash fixed; face colour jump at the layout change |
| v3 | "Make the screen text readable on a phone" | 138 lines, 3 files | **FAIL 3**: every picture check passes |
| v4 | "Hit -14 LUFS, smooth the room tone, let it breathe after the last word" | 58 lines, 2 files | **FAIL 1**: room-tone steps at 4 of 22 joins; the script diff (first run) found 7 misheard words |
| v5 | Fix clipped word endings ("fast" heard as "fat", "apps" as "app") and one wrong caption | 38 lines, 2 files | **FAIL 2**: room-tone steps at 4 of 22 joins; 2 words to check by ear |
| v6 (vdi-studio 0.2.0) | "Make these not limitations anymore" (room tone, by-hand list, mishearings) | template + 3 new tools | **PASS**, every quick-gate check (largest join step 1.8 dB) with [vdi#3](https://github.com/ASV-Labs/vdi/pull/3); release gate 2 FAIL to justify (a head move after a jump cut; one word ending against a noisy room); listen list 2 words |

| | Baseline hand edit | Remotion + v2, v5 |
|---|---|---|
| Length | 52.5 s | 40.7 s |
| Loudness / true peak | -14.1 LUFS / -1.8 dBTP | -14.2 LUFS / -2.1 dBTP |
| Tail after the last word | 0.74 s | 0.69 s |
| Smallest text held | 20 px | ≥ 28 px everywhere (terminals 40 px) |
| VDI checks failed | 4 (+1 warn) | 2 |
| Render, 41 s at 1080x1920 (4-core box) | n/a | 129 to 142 s |
| `vdi check` | 48 s | 37 to 50 s (+15 s transcription for the script diff) |
| Can it be re-made or changed safely? | No | Yes, from the raw take and the spec |

- **The gate is what made the edits good, not just done.** Every v1 defect was real, and each round's fix was driven
  by a numbered failure with a timestamp. The script diff found the worst bug: the cut was clipping final consonants,
  which only shows up when someone listens or another model transcribes. `build.py` now counts bright high-frequency
  energy as voice, and the workflow runs the script diff on every render.
- **Remotion paid off again on screens.** Re-typesetting terminals as 40 px text fixed readability in one round;
  shrinking screenshots can't.
- **The audio is where the work is**, and it lives in Python. Room-tone steps still fail at 4 joins on a webcam mic
  with about 15 dB between voice and room. A louder bed made the gate pass only by hiding speech from it, so it wasn't
  shipped. The real fix is at the source: a better mic, or 10 s of room tone per take.
- **v2 did its job quietly**, and enforced layout (it refused a save with JSON under `assets/`).
- **Single-model transcription is noisy** for the script diff; borderline words flip between runs. VDI asks for two
  agreeing models for a reason; until then, a human listens at the flagged times.

## Scores (1 to 5)

| Test | Pipeline | Output quality | Time to first render | Ease of edits | Agent-friendliness | Cost |
|---|---|---|---|---|---|---|
| 01 | v2 + Python/ffmpeg | 4 | 4 | 3 | 5 | 5 (free) |
| 01 | Remotion | 4 | 4 | 5 | 4 | 4 (free up to 3 people) |
| 02 | Remotion + v2 | 5 | 4 | 5 | 4 | 4 |
| 02 | Python/ffmpeg + v2 | 5 | 5 | 2 | 3 | 5 |
| 03 | Remotion + v2 + VDI | 4 | 3 | 4 | 5 | 5 |
| 03 | Baseline hand edit | 3 | n/a | 1 | 1 | 5 |

## v0.2.0: the three limits, measured

Same take, same spec, the template from 0.2.0 (`vdi-studio gate` and `vdi-studio release --skip-asr`):

| | v5 (0.1.0) | v6 (0.2.0) |
|---|---|---|
| Quick gate | FAIL 2 (room tone at 4 joins, 2 words) | PASS (with vdi#3) |
| Room-tone floor steps at joins (old VDI measure) | 4 joins over 4 dB | floor is one continuous bed; VDI fix in vdi#3 |
| Largest speech step at a join | under 2 dB | 1.8 dB |
| Voice quality, DNSMOS SIG / OVRL (take 3.59 / 3.00) | not measured | 3.50 / 3.13 |
| Words to listen to | the whole take | 2 (where Whisper and Parakeet disagree) |
| Release gate | not run | 11 PASS, 2 FAIL (listed in the ship notes) |
| Things left for people | 7-item checklist | review, owner OK, a look at the face, 2 words |

What we learned on the way: VDI's join check flagged room-tone steps on the *uncut* raw take (it read word decays as
room tone), and one bad face-detector box read as a colour jump. Both are fixed upstream in vdi#3, with a selftest
fixture and a lesson. The new captions-vs-face check found a real overlap in split screens (caption on the forehead)
and the template now frames for it. A louder room-tone bed would also have passed the join check; it would have hidden
speech, so the build never lets the bed exceed the take's own room level.
