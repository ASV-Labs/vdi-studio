# Third-party notices

vdi-studio's own code, docs and example media are MIT (see [LICENSE](LICENSE)). It installs or ships the following,
each under its own licence. None of them is vendored except the two font files.

| Component | Used for | Licence | Shipped here? |
|---|---|---|---|
| [Remotion](https://www.remotion.dev) 4.0.548 (`remotion`, `@remotion/cli`, `@remotion/fonts`) | Rendering the picture | [Remotion License](https://www.remotion.dev/docs/license): free for individuals, for-profit organisations with up to 3 employees, non-profits and evaluation; **a paid Company License is required for companies with 4 or more employees** | No, installed by `npm` from `package.json` |
| [v2](https://github.com/agentnativeinc/v2) | Versions, review page, sharing | MIT, Agent Native Inc. | No, installed by its own installer |
| [VDI](https://github.com/ASV-Labs/vdi) | Quality gate, platform specs, MCP guidance | Code MIT, corpus CC BY 4.0, ASV Labs | No, cloned by `setup.sh` |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and [Systran/faster-whisper-small](https://huggingface.co/Systran/faster-whisper-small) | Offline transcripts | MIT (weights converted from OpenAI Whisper, MIT) | No, downloaded by `setup.sh` |
| [Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) int8, as packaged by [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) | Second speech model for the two-model transcript | Weights CC BY 4.0, NVIDIA; sherpa-onnx Apache-2.0 | No, downloaded by `setup.sh` (sha256-checked) |
| [DNSMOS P.835](https://github.com/microsoft/DNS-Challenge/tree/master/DNSMOS) (`sig_bak_ovr.onnx`) | Voice quality score in the automated review | CC BY 4.0, Microsoft (Reddy, Gopal, Cutler: "DNSMOS P.835", ICASSP 2022) | No, downloaded by `setup.sh` (sha256-checked) |
| OpenCV (`opencv-python-headless` 4.x, Haar face cascade), ONNX Runtime, SciPy, pytesseract | Face detection, running DNSMOS, release-gate maths, OCR | Apache-2.0 / MIT / BSD / Apache-2.0 | No, installed by `pip` |
| React, React DOM, TypeScript | Remotion compositions | MIT / Apache-2.0 | No, installed by `npm` |
| FFmpeg, Tesseract, Node.js, Python, NumPy, Pillow | Media, OCR, runtime | LGPL/GPL (FFmpeg build-dependent), Apache-2.0, MIT, PSF, BSD, MIT-CMU | No, system packages |
| Barlow Semi Condensed Bold (`barlow-semi-condensed-latin-700-normal.woff2`) | Captions, titles | SIL OFL 1.1, Copyright 2017 The Barlow Project Authors | **Yes**, in `templates/*/assets/imported/fonts/`, licence in `templates/*/src/licenses/fonts-OFL.txt` |
| JetBrains Mono Medium (`JetBrainsMono-Medium.ttf`) | Terminal screens | SIL OFL 1.1, Copyright 2020 The JetBrains Mono Project Authors | **Yes**, in `templates/talking-head/assets/imported/fonts/`, licence in `templates/talking-head/src/licenses/fonts-OFL.txt` |
| espeak-ng | Voicing the synthetic example take (only `make_example.py` uses it) | GPL-3.0 | No. The generated audio is ours (MIT) |

Optional: `setup.sh` can fetch the Whisper weights from a third-party npm mirror (`WHISPER_NPM_MIRROR=1`) when Hugging
Face is blocked; it checks a pinned sha256 before using them.
