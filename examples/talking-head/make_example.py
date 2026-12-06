#!/usr/bin/env python3
"""Regenerate the synthetic example take for the talking-head template. You don't need to run this:
the outputs are committed. It exists so anyone can see (and remake) exactly how the example media was made.

  python3 examples/talking-head/make_example.py

Makes, in this folder:
  take.mp4        a 1920x1080 "presenter": a drawn avatar whose mouth follows a synthetic voice (espeak-ng),
                  with a fluffed opening line, an "um", a dropped sentence and long pauses for the edit to remove
  screen-1.png    a made-up dashboard screenshot for the "demo" beat
Then transcribe it once with `vdi-studio transcribe take.mp4 words-raw.json` (committed as words-raw.json).

Needs: espeak-ng, ffmpeg, python3 with numpy and Pillow. Nothing here is a real person or product.
"""
import subprocess, tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
SR, FPS, W, H = 48000, 30, 1920, 1080

# What the "presenter" says, with the mistakes a real take has. The example edit keeps only the clean lines.
SSML = """<speak>
<break time="1500ms"/>
So this is, um. <break time="700ms"/> Let me start again. <break time="1200ms"/>
Your next video is a JSON file. <break time="900ms"/>
I'm Timmeh, and this presenter is synthetic. <break time="800ms"/>
Here's what the screen looks like. <break time="600ms"/>
This sentence gets cut from the edit. <break time="900ms"/>
One command, and it checks its own work. <break time="1400ms"/>
Star the repo for the next one.
<break time="1500ms"/>
</speak>"""


def sh(*cmd, **kw):
    return subprocess.run(cmd, check=True, **kw)


def voice(tmp):
    wav = tmp / "tts.wav"
    sh("espeak-ng", "-m", "-v", "en-us+m3", "-s", "150", "-p", "40", "-w", str(wav), SSML)
    pcm = sh("ffmpeg", "-v", "error", "-i", str(wav), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-", capture_output=True).stdout
    x = np.frombuffer(pcm, np.float32).copy()
    x *= 0.5 / (np.abs(x).max() + 1e-9)
    rng = np.random.default_rng(7)  # room tone: quiet pink-ish noise, so the build's room-tone logic has something real to do
    n = np.cumsum(rng.normal(0, 1, len(x))).astype(np.float32)
    n -= np.convolve(n, np.ones(480) / 480, "same")
    n *= 10 ** (-52 / 20) / (np.sqrt((n ** 2).mean()) + 1e-9)
    return x + n


def screen():
    img = Image.new("RGB", (1600, 900), "#10131c")
    d = ImageDraw.Draw(img)
    try:
        # big on purpose: the screen is shown at about half size, and VDI wants text >= 28 px on the final frame
        f = ImageFont.truetype("DejaVuSans-Bold.ttf", 66); s = ImageFont.truetype("DejaVuSans-Bold.ttf", 62)
    except OSError:
        f = s = ImageFont.load_default()
    d.rectangle([0, 0, 1600, 130], fill="#171c2a")
    d.text((50, 28), "Renders", font=f, fill="#F4F8FF")
    rows = [("teaser  v4", "PASS", "#3fb950"), ("tour  v2", "FAIL", "#FF6B3D"), ("update  v7", "PASS", "#3fb950")]
    for i, (name, status, col) in enumerate(rows):
        y = 190 + i * 230
        d.rounded_rectangle([40, y, 1560, y + 190], 24, fill="#1a2140")
        d.text((90, y + 58), name, font=f, fill="#F4F8FF")
        d.text((1250, y + 60), status, font=s, fill=col)
    img.save(HERE / "screen-1.png", optimize=True)


def take(audio, tmp):
    hop = SR // FPS
    frames = len(audio) // hop
    env = np.array([np.sqrt((audio[i * hop:(i + 1) * hop] ** 2).mean()) for i in range(frames)])
    env = np.clip((20 * np.log10(env + 1e-9) + 45) / 30, 0, 1)
    bg = Image.new("RGB", (W, H))
    g = np.linspace(0, 1, H)[:, None, None]
    bg = Image.fromarray((np.array([30, 34, 52]) * (1 - g) + np.array([58, 48, 44]) * g).astype(np.uint8).repeat(W, 1))
    lamp = Image.new("L", (W, H), 0)
    ImageDraw.Draw(lamp).ellipse([1250, -300, 2300, 700], fill=90)
    bg = Image.composite(Image.new("RGB", (W, H), (255, 214, 170)), bg, lamp.filter(ImageFilter.GaussianBlur(160)))
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
                          "-i", "-", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", str(tmp / "voice.f32"),
                          "-c:v", "libx264", "-preset", "slow", "-crf", "28", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
                          "-shortest", "-movflags", "+faststart", str(HERE / "take.mp4")], stdin=subprocess.PIPE)
    cx, cy = W // 2, 470  # eyes near the upper third, chin at 2/3: room for captions under the face (S-CAPTION-FACE)
    for i in range(frames):
        im = bg.copy(); d = ImageDraw.Draw(im)
        sway = int(6 * np.sin(i / 37)); bob = int(4 * np.sin(i / 23))
        d.rounded_rectangle([cx - 330 + sway, cy + 260, cx + 330 + sway, H + 60], 140, fill="#2b3a5c")  # shoulders
        d.rectangle([cx - 55 + sway, cy + 180, cx + 55 + sway, cy + 290], fill="#c98e6b")              # neck
        d.ellipse([cx - 190 + sway, cy - 250 + bob, cx + 190 + sway, cy + 230 + bob], fill="#d9a07c")  # face
        d.chord([cx - 200 + sway, cy - 270 + bob, cx + 200 + sway, cy + 60 + bob], 180, 360, fill="#3a2a22")  # hair
        blink = (i % 110) in (0, 1, 2)
        for ex in (-70, 70):
            ey = cy - 20 + bob
            d.ellipse([cx + ex - 22 + sway, ey - (3 if blink else 18), cx + ex + 22 + sway, ey + (3 if blink else 18)], fill="#20242e")
        m = env[i]
        d.rounded_rectangle([cx - 60 + sway, cy + 110 + bob - int(4 + 34 * m), cx + 60 + sway, cy + 110 + bob + int(4 + 34 * m)],
                            30, fill="#8e4448")
        p.stdin.write(im.tobytes())
    p.stdin.close(); p.wait()


if __name__ == "__main__":
    import sys
    if "--screen-only" in sys.argv:
        screen(); sys.exit(0)
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        a = voice(tmp)
        (tmp / "voice.f32").write_bytes(a.astype(np.float32).tobytes())
        screen()
        take(a, tmp)
    print("wrote take.mp4 and screen-1.png; now: vdi-studio transcribe take.mp4 words-raw.json")
