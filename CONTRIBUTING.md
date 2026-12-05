# Contributing

Thanks for helping. Small, focused pull requests are easiest to review.

## Set up

```bash
bin/vdi-studio setup && vdi-studio doctor
bash tests/smoke.sh          # scaffolds both templates, renders, gates, saves and ships (about 4 minutes on 4 cores)
```

`SMOKE_NO_V2=1 bash tests/smoke.sh` runs everything except `v2 save` and `ship` if you don't have v2 installed.

## What we ask

- **Keep the edit in the spec.** New features go in `edit-spec.json` (documented in the template's `SPEC.md`), read by
  `scripts/build.py` and drawn by `src/Main.tsx`. No times or words hard-coded in `Main.tsx`.
- **Render and gate before you open the PR.** If you change a template, include the `vdi-studio gate` output for its
  example in the PR description. Never loosen a check to make a render pass; fix the render.
- **Free and offline by default.** A paid or online dependency needs an opt-in flag and a line in the README.
- **No personal media.** Examples must be synthetic or clearly licensed for redistribution. No real faces or voices
  without written consent, no transcripts of real people, no credentials anywhere (including `v2 save` messages).
- **Fonts as files** with their licence in `src/licenses/`.
- Shell scripts must run on macOS's bash 3.2 and Linux bash 5. Python must run on 3.10 to 3.13.

## Reporting a problem

Open an issue with the command you ran, `vdi-studio doctor` output, and the gate report (`src/gate/<format>.txt`) if
it's about a render. Please don't attach footage of real people to public issues.
