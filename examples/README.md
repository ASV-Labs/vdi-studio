# Examples

| Folder | What | Used by |
|---|---|---|
| `talking-head/` | A synthetic 24 s take (`take.mp4`, a drawn presenter voiced by espeak-ng), its faster-whisper transcript (`words-raw.json`), a made-up screen (`screen-1.png`) and one accepted mishearing (`vdi-accepted.txt`) | `vdi-studio new talking-head <slug> --example` |

The take has the mistakes a real one has, so the template's default `edit-spec.json` can show off the edit: a fluffed
first line and an "um" (cut), a whole sentence that isn't in any beat (dropped), long pauses (tightened), and a word
the transcript mishears ("Star the repo" heard as "Start the repo", fixed with `caption` and `vdi-accepted.txt`).

The motion-graphics template needs no example media: its spec renders as is with a generated score.

Everything here is synthetic and MIT like the rest of the repo. `talking-head/make_example.py` remakes it.
