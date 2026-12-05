# Motion-graphics template: edit-spec.json reference

For promos, explainers, title-driven clips, b-roll with text: anything where the picture is designed, not filmed.
One spec renders every format you list (16:9, 9:16, 1:1, 4:5); text reflows to each.

**How it works.** `scripts/build.py` checks the spec, builds the audio mix (`assets/generated/mix.wav`) and writes
`src/timeline.json`. `src/Main.tsx` draws each scene from that timeline. `scripts/render.sh` runs both and renders
`out/final-<format>.mp4` for each format (the first one is also `out/final.mp4`, which v2 shows).

## Fields

| Field | What it does |
|---|---|
| `title` | The video's name (also the README's first line, which v2.video shows). |
| `fps` | 30 unless there's a reason. Footage you use should match it. |
| `formats` | Any of `16x9`, `9x16`, `1x1`, `4x5`. One render each. |
| `platforms` | Where it ships: `youtube-shorts`, `tiktok`, `instagram-reels`, `x`, `linkedin`, `youtube-long`. The gate checks each format against the first platform of its shape; `ship.py` writes per-platform notes. |
| `brand` | `font_file` (under `assets/`), `font_family`, colours `bg`, `bg2`, `text`, `muted`, `accent`. |
| `background` | `{"kind": "gradient"}` (two drifting lights), or `{"kind": "image" or "video", "src": "imported/x.mp4", "dim": 0.45}`. |
| `scenes[]` | Each has `id`, `kind`, `start`, `end` (seconds in the finished video, at least 1 s long). Kinds below. |
| `audio.music` | `"score"` (a quiet bed generated here, free and royalty-free), a file under `assets/` (looped/trimmed to length), or `null`. |
| `audio.score` | `{"bpm": 100, "root_hz": 110}` for the generated bed. |
| `audio.music_db` | Music level before the final loudness pass (negative = quieter relative to VO and SFX). |
| `audio.vo`, `audio.vo_at`, `audio.vo_script` | Optional voice-over file, its start time, and its script (written to `src/script.txt` so VDI can check what is said). Music ducks under it automatically. |
| `audio.sfx[]` | `{"src": "imported/whoosh.wav", "at": 3.5, "db": -3}` |
| `audio.target_lufs`, `audio.true_peak` | House master: -14 LUFS, -1.5 dBTP. |

## Scene kinds

| Kind | Fields | Notes |
|---|---|---|
| `title` | `text`, `sub`, `anim` (`rise`, `fade`, `none`), `underline`, `size` (px at 1080) | Centred in the safe box; wraps on narrow formats. |
| `bullets` | `heading`, `items[]` | Items reveal one by one across the scene. Keep to 4 or fewer. |
| `lower-third` | `name`, `role` | Bottom left of the safe box. |
| `media` | `src` (image or video under `assets/`), `fit` (`cover` full bleed, `contain` whole picture in the safe box), `zoom` `[from, to]`, `caption` | Cuts in and out hard (no fade), so VDI doesn't count flash frames. |
| `end` | `line1`, `line2` | Holds to the last frame. Put the URL or call to action here. |

## Rules baked in (from VDI and tests 01 to 03)

- Every word stays inside the house safe zone (top 8 %, bottom 20 %, left 4 %, right 12 % of the frame) and is at least 30 px.
- No half of the frame is ever flat black (VDI G-BLACK); the gradient background guarantees it.
- Text fades over 0.35 s; pictures cut hard.
- New look? Change `Main.tsx`. New words or timing? Change the spec. Don't hard-code times in `Main.tsx`.
