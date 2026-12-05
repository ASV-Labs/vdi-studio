<div align="center">

# vdi-studio

**Make, edit and ship video with any coding agent. The edit is a JSON file, every version is saved,
and nothing ships until a quality gate has watched the rendered file.**

[![CI](https://github.com/ASV-Labs/vdi-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/ASV-Labs/vdi-studio/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-3fb950)](LICENSE)
![macOS and Linux](https://img.shields.io/badge/runs%20on-macOS%20%C2%B7%20Linux-8b949e)
![Cost: free](https://img.shields.io/badge/toolchain-free-3fb950)

**[Quickstart](#quickstart) · [The loop](#the-loop) · [Templates](#templates) · [Use it from an agent](#use-it-from-an-agent) · [Benchmark](docs/benchmark.md) · [Playbook](docs/workflow.md)**

</div>

<img alt="Four frames from the talking-head example in 9:16: the hook with word-by-word captions, a name card, a product screen above the presenter, and the end card." src="docs/assets/talking-head-example.jpg" width="100%">
<sub>The talking-head example, rendered from <code>edit-spec.json</code> and a synthetic take. The edit dropped a fluffed opening,
an "um" and a whole sentence; it passes every automated <a href="https://github.com/ASV-Labs/vdi">VDI</a> check in both 9:16 and 16:9.</sub>

## Why

Agents are good at editing text and bad at judging video. vdi-studio plays to that:

- **The edit is text.** `edit-spec.json` says which words to keep, what's on screen and when, and the audio targets.
  An agent changes the spec; a build script and [Remotion](https://www.remotion.dev) turn it into pixels. Diffs are readable.
- **Every request is a version.** [v2](https://github.com/agentnativeinc/v2) saves each round with the prompt that asked
  for it, what changed and at which second, and the render. Any version comes back exactly; `v2 diff` is a review page
  with timed comments the agent reads back.
- **A gate watches the result.** [VDI](https://github.com/ASV-Labs/vdi) checks the rendered file (loudness, flash shots,
  black panels, text size and safe zones, clipped endings, audio joins, and said-versus-scripted words) and reports
  each failure with a timestamp. `ship` refuses a file the gate didn't pass on that exact render.

All of it is free, runs offline on a laptop, and has no vendor account in the loop.

## Quickstart

Needs macOS or Linux with `git`, `ffmpeg`, `tesseract`, Node 18+ and Python 3.10 to 3.13
(macOS: `brew install ffmpeg tesseract node python@3.12`; setup installs missing ones if Homebrew is there).

```bash
git clone https://github.com/ASV-Labs/vdi-studio && cd vdi-studio
curl -fsSL https://v2.video/install.sh | sh   # v2, the version layer (needs ~/.local/bin on PATH)
bin/vdi-studio setup                          # Python venv + VDI + Remotion 4.0.548 + Whisper model, into runtime/
vdi-studio doctor                             # OK, or the one command that fixes each missing piece
```

Make the example talking-head short, gate it, save it and ship it:

```bash
vdi-studio new talking-head demo "My first short" --example
cd workspace/projects/*_demo
vdi-studio render        # out/final-9x16.mp4 and out/final-16x9.mp4 (about 1.5 min on 4 cores)
vdi-studio gate          # VDI on each format; reports in src/gate/
v2 save -m "first cut; gate: pass" --prompt "make the example" --model my-agent --change "0:00-0:13 video first cut"
vdi-studio ship          # delivery masters + per-platform ship notes in workspace/finals/
```

Or a motion-graphics piece, which needs no media at all:

```bash
vdi-studio new motion-graphics teaser "Launch teaser"
cd workspace/projects/*_teaser && vdi-studio render && vdi-studio gate
npx remotion studio      # live preview in the browser while you edit
```

<img alt="Four frames from the motion-graphics example in 16:9: a title with an underline, a bullet list, a lower third and an end card." src="docs/assets/motion-graphics-example.jpg" width="100%">

Projects go in `./workspace/` (git-ignored). Set `VDI_STUDIO_WORKSPACE=/path/to/videos` to keep them elsewhere.

## The loop

```
 brief ─► new ─► import ─► edit-spec.json ─► render ─► gate ─► v2 save ─► v2 diff ─┐
                                ▲                                                  │
                                └────────────────── next request ◄─────────────────┤
                                                                                   └─► ship
```

| Step | Command | What it does |
|---|---|---|
| Scaffold | `vdi-studio new <template> <slug> "Title"` | Project folder, `v2 init`, template, brief, shared Remotion link |
| Bring media in | `v2 import <file>` | Copies into `assets/imported/`; originals are never touched |
| Transcribe a take | `vdi-studio transcribe assets/imported/take.mov src/data/words-raw.json` | Word-timed transcript, offline (faster-whisper) |
| Edit | change `edit-spec.json` | The edit. Look and layout live in `src/Main.tsx` |
| Render | `vdi-studio render` | `scripts/build.py` (audio, cuts, timeline), then Remotion for every format |
| Gate | `vdi-studio gate` | VDI on every render; transcribes the render to compare with the script |
| Save | `v2 save -m ... --prompt ... --change ...` | One version per finished request, gate result in the message |
| Review | `v2 diff`, `v2 comments` | Watch, compare, leave timed comments; the agent reads them back |
| Ship | `vdi-studio ship [--accept ID --reason "..."]` | Refuses unless saved and gated on the same sha256; exports H.264 masters at -14 LUFS |

The full playbook, with platform specs, the rules every agent follows and the traps we already hit, is
[docs/workflow.md](docs/workflow.md).

## Templates

| Template | For | The spec holds |
|---|---|---|
| [`talking-head`](templates/talking-head/SPEC.md) | Someone speaking to camera, with screens, typed terminals, captions, name and end cards | The sentences to keep, word for word. `build.py` finds them in the take, cuts pauses and dropped lines, crossfades every join, lays room tone under the pauses and hits -14 LUFS / -1.5 dBTP |
| [`motion-graphics`](templates/motion-graphics/SPEC.md) | Promos, explainers, title cards, b-roll with text | Scenes (`title`, `bullets`, `lower-third`, `media`, `end`) with times, brand colours and font, music or a generated score, voice-over, SFX |

Both render any of 16:9, 9:16, 1:1 and 4:5 from one spec, keep every word inside the platform safe zone at 28 px or
more, and ship their fonts as files (no Google Fonts at render time).

## Use it from an agent

The repo and every project it makes carry an `AGENTS.md`, so Claude Code, Codex, Cursor, Gemini CLI or a plain script
follow the same loop. Point your agent at the repo and ask for a video; it will scaffold, edit the spec, render, gate
and save. For guidance while writing scripts and planning shots, add VDI's MCP server:

```bash
claude mcp add vdi -- vdi mcp     # or the equivalent in your agent; `vdi` is installed by setup
```

Sandboxed agents (cloud containers, VMs without npm) can do the npm install and render inside the sandbox and copy
`out/` and `assets/generated/` back. If Remotion can't download its browser, point `REMOTION_BROWSER` at a Chrome
headless shell.

## What we measured

We ran the same briefs through v2 + Python/ffmpeg and v2 + Remotion, then re-cut a real 66 s webcam take and gated it
([docs/benchmark.md](docs/benchmark.md)). Short version: Remotion made visual edits 3 to 6 times less code than ffmpeg
filter graphs; Python + ffmpeg got audio and timing right first time; v2 cost about 0.1 s per save and made every fix a
visible version; and the VDI gate is what turned "done" into "good" (the re-cut failed 2 checks against the hand edit's 4,
and its script check caught the cut clipping final consonants).

## Limits, honestly

- The talking-head cut was tuned on one presenter, one room and a webcam mic. Room-tone steps at joins (VDI
  `G-JOIN-LEVEL`) remain on low-quality mics; the fix is at the source (better mic, 10 s of room tone per take).
- A gate PASS is necessary, not sufficient. VDI lists what it can't check (face processing, whether a claim is true,
  how a voice sounds); `ship` writes those into the ship notes as a by-hand checklist.
- Single-model transcription mishears borderline words. Accept known mishearings in `src/vdi-accepted.txt`, and listen.
- Tested on macOS (Apple silicon) and Ubuntu. Windows: use WSL.

## Licences and credits

vdi-studio is [MIT](LICENSE). It builds on other people's work, each under its own terms (details in [NOTICE.md](NOTICE.md)):

- **[Remotion](https://www.remotion.dev)** is source-available, not MIT. It's free for individuals, for-profit
  organisations with up to 3 employees, non-profits, and evaluation; **companies with 4 or more employees need a
  [Remotion company licence](https://www.remotion.dev/docs/license)**. Check its terms before you use this commercially.
- **[v2](https://github.com/agentnativeinc/v2)** (MIT, Agent Native Inc.) for versions and review.
- **[VDI](https://github.com/ASV-Labs/vdi)** (code MIT, corpus CC BY 4.0, ASV Labs) for the quality gate.
- **[faster-whisper](https://github.com/SYSTRAN/faster-whisper)** (MIT) and OpenAI Whisper weights (MIT) for transcripts.
- Fonts: **Barlow Semi Condensed** and **JetBrains Mono**, both SIL Open Font License 1.1 (licence text in each template's `src/licenses/`).
- The example presenter, voice and screen are synthetic (drawn with Pillow, voiced by espeak-ng); see
  [`examples/talking-head/make_example.py`](examples/talking-head/make_example.py).

Made by [ASV Labs](https://github.com/ASV-Labs). Issues and pull requests welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).
