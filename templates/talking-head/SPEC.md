# Talking-head template: edit-spec.json reference

For someone speaking to camera, with optional product screens, typed terminals, captions, name card and end card.
The edit is text: you list the sentences to keep, and `scripts/build.py` finds them in the raw take by their word
timings, cuts out everything else, and rebuilds the audio cleanly. Built and proven on a real 66 s webcam take (docs/benchmark.md, test 03).

**Try it first:** `vdi-studio new talking-head demo --example` copies in a synthetic take (a drawn presenter with a
fluffed first line, an "um", a dropped sentence and a misheard word) so you can see every feature work before you film.

**Steps.**
1. `v2 import <take.mov>` (lands in `assets/imported/`), plus any screen images or clips. Point `source.take` at it.
2. Transcribe the take once: `vdi-studio transcribe assets/imported/<take> src/data/words-raw.json --vocab "names, jargon"`.
3. Read the transcript (it prints with times). Write `beats` in `edit-spec.json`: each `say` is a run of words copied
   exactly as the transcript spells them. If the transcript misheard a word, keep its spelling in `say` and put the
   right words in `caption` (same number of words).
4. `vdi-studio render` (or `bash scripts/render.sh`) renders `out/final-<format>.mp4` for every format.

## Fields

| Field | What it does |
|---|---|
| `formats` | `9x16` (default, tuned on real webcam footage) and/or `16x9` (speaker full frame; with a screen, screen left and speaker right). |
| `platforms` | As in the motion-graphics template. The gate uses the first one of each shape. |
| `brand.bg` | Background colour behind screens. |
| `source.take` | The raw take under `assets/imported/`. Any codec; it's converted to seekable H.264 once. |
| `source.words` | The word-timed transcript (`src/data/words-raw.json`). |
| `source.face_center_x` | Where the face is across the take, 0 to 1. The crop centres on it. |
| `source.vocab` | Names and jargon; helps the gate's transcription of the render spell them. |
| `audio.pre_pad` / `post_pad` | Breath kept before / after each run of words (s, defaults 0.08 / 0.25; the cut also follows a word's real decay up to 0.5 s). Never runs into a neighbouring word. |
| `audio.max_gap` | Pauses longer than this inside a beat are cut (s). |
| `audio.tail` | Hold after the last word's sound ends (s, default 0.72; the end of the sound is measured, not taken from the transcript). Lands inside both VDI windows: quick gate 0.58-0.85 s, release gate 0.6-1.0 s. |
| `audio.min_shot` | No picture cut shorter than this (s). |
| `audio.room_tone` | `[start, end]` of a silent stretch in the take, or `null` to find the quietest second automatically. |
| `audio.denoise_db` | How far the denoiser may pull noise down (dB, default 18). It learns the noise from the room-tone second. |
| `audio.room_fill`, `audio.bed_db`, `audio.fill_pre`, `audio.fill_post` | Between words, cross-fade the take's own noise to one continuous room-tone bed (default on) at `bed_db` relative to the take's denoised room level (default 0: never louder than the real room). `fill_pre`/`fill_post`: breath kept before and decay kept after each word (s, defaults 0.06 / 0.25). |
| `audio.level_match_db`, `audio.level_strength` | Slow speech-level ride towards the take's median (max dB, default 6; strength 0-1, default 0.8), then a per-join trim so both sides of every join meet (max 4 dB). 0 turns both off. |
| `audio.face_match` | Match face brightness across jump cuts (default true; needs OpenCV from `vdi-studio setup`). |
| `captions` | `max_words` per card, `font_px` (at 1080 wide), `center_x`, `top_y`, `split_top_y` (when a screen is up), `accent` (active word). |
| `name_card` | `name`, `role`, `beat` (the beat it appears on). Optional. |
| `end_card` | `line1`, `line2`, `beat`. Holds to the end. Optional. |
| `beats[]` | `id`, `say`, optional `caption`, optional `screen`. |
| `beats[].screen` | `{"kind": "image", "file": "imported/x.png", "focus": [x, y, w, h]}` (punch in on that box, in the image's pixels), `{"kind": "video", "file": "imported/x.mp4", "from": 12.0, "focus": [...]}`, or `{"kind": "terminal", "lines": [...], "type_on": true}` (typeset, always readable; typing ends with 1.8 s to spare). Optional on any screen: `"evidence"`, the exact line that proves what is said (the release gate checks it is readable for 1.6 s; a terminal defaults to its last line), and `run_id` / `source_label` / `claim` for the release gate's run checks. |
| `layout` | Vertical layout numbers at 1080x1920: screen column, the line where the speaker box starts (`split_top`), how far the speaker is zoomed in that box (`split_zoom`) and how much is cropped off the top (`split_crop_y`, 0 = keep the top; low keeps headroom for the caption). The gate's S-CAPTION-FACE check fails a render where a caption lands on the face. |

## What `build.py` writes

`assets/generated/take.mp4` (picture), `assets/generated/voice.wav` (cut, crossfaded, room-tone bed, -14 LUFS, true peak ≤ -1.5 dBTP),
`src/timeline.json` (everything Remotion draws), `src/script.txt` (what is said, for VDI's script check).

## Known limit

Room-tone steps at some joins (VDI G-JOIN-LEVEL) on webcam-mic takes: there's only about 15 dB between voice and room.
A louder bed hides it from the gate without fixing it, so don't. Fix at the source: a lav or USB mic, and record 10 s of
silence at the start of every take. Until then ship with `vdi-studio ship --accept G-JOIN-LEVEL --reason "..."` only after listening at the flagged times.

## Misheard words

When the transcript spells a word wrong (the example's "Start the repo" is really "Star the repo"), keep the
transcript's spelling in `say` so the cut can find it, put the right words in `caption`, and add the pair to
`src/vdi-accepted.txt` (`start the repo => star the repo`) so the gate's script check doesn't flag the transcription error.
