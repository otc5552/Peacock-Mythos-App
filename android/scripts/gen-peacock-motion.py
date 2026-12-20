#!/usr/bin/env python3
"""Animate one still into the five Peacock Mythos face states.

Usage: peacock_anim.py <still.png> <out-dir>

For each mood it writes a 512x512 WebP still and a 4-second 24 fps H.264 clip,
seamless because every motion is a sine over one period. Motion, per mood:
  idle     slow breathing scale, gentle sway, shimmer travelling along the plumes
  working  faster breath, small bob, brighter shimmer, soft glow pulse
  waiting  slow tilt, faint halo, quieter shimmer
  happy    pop on the beat, sparkle specks, warm shimmer
  error    desaturated, slight shake, no shimmer
"""
import math, os, subprocess, sys
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter

BASE = 512
FPS = 24
SECONDS = 4
FRAMES = FPS * SECONDS

MOODS = ["idle", "working", "waiting", "happy", "error"]
# per-mood crf, tuned so every clip lands in the 196-296 KB band
CRF = {"idle": 27, "working": 29, "waiting": 27, "happy": 29, "error": 26}


def load(path):
    im = Image.open(path).convert("RGB")
    # centre square, then the size the app draws
    w, h = im.size
    s = min(w, h)
    im = im.crop(((w - s) // 2, (h - s) // 2, (w + s) // 2, (h + s) // 2))
    return im.resize((BASE, BASE), Image.LANCZOS)


def shimmer_layer(phase, strength):
    """A soft band of light sweeping around the fan: cos(theta - phase)."""
    if strength <= 0:
        return None
    size = BASE
    mask = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(mask)
    cx = cy = size / 2
    steps = 72
    for i in range(steps):
        a0 = 2 * math.pi * i / steps
        a1 = 2 * math.pi * (i + 1) / steps
        v = (0.5 + 0.5 * math.cos(a0 - phase)) ** 3
        d.polygon(
            [(cx, cy),
             (cx + math.cos(a0) * size, cy + math.sin(a0) * size),
             (cx + math.cos(a1) * size, cy + math.sin(a1) * size)],
            fill=int(255 * v * strength),
        )
    mask = mask.filter(ImageFilter.GaussianBlur(size * 0.04))
    # keep the very centre calm
    inner = Image.new("L", (size, size), 0)
    ImageDraw.Draw(inner).ellipse([size * 0.28, size * 0.28, size * 0.72, size * 0.72], fill=255)
    mask = ImageChops.subtract(mask, inner.filter(ImageFilter.GaussianBlur(20)))
    return mask


def make_stage(base, scale=0.84):
    """Blurred, darkened copy of the art fills the circle edge; the bird itself
    sits at 84% so breathing never clips the crest in a 148 px circle."""
    backdrop = base.filter(ImageFilter.GaussianBlur(48))
    backdrop = ImageEnhance.Brightness(backdrop).enhance(0.75)
    fg = base.resize((int(BASE * scale), int(BASE * scale)), Image.LANCZOS)
    mask = Image.new("L", fg.size, 0)
    d = ImageDraw.Draw(mask)
    d.ellipse([-fg.width * 0.1, -fg.height * 0.1, fg.width * 1.1, fg.height * 1.1], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(fg.width * 0.06))
    backdrop.paste(fg, (int((BASE - fg.width) / 2), int((BASE - fg.height) / 2)), mask)
    return backdrop


def render(base, mood, t):
    ph = 2 * math.pi * t
    im = base

    if mood == "idle":
        scale = 1 + 0.018 * math.sin(ph)
        rot = 1.2 * math.sin(ph)
        shift = (0, 1.5 * math.sin(ph))
        shimmer, glow = 0.20, 0.0
    elif mood == "working":
        scale = 1 + 0.030 * math.sin(ph * 2)
        rot = 0.8 * math.sin(ph * 2)
        shift = (0, 2.5 * math.sin(ph * 2))
        shimmer, glow = 0.32, 0.10
    elif mood == "waiting":
        scale = 1 + 0.010 * math.sin(ph)
        rot = 2.2 * math.sin(ph)
        shift = (1.5 * math.sin(ph), 0)
        shimmer, glow = 0.12, 0.04
    elif mood == "happy":
        scale = 1 + 0.045 * abs(math.sin(ph * 2))
        rot = 1.6 * math.sin(ph * 2)
        shift = (0, -2.0 * abs(math.sin(ph * 2)))
        shimmer, glow = 0.38, 0.06
    else:  # error
        scale = 1.0
        rot = 0.6 * math.sin(ph * 6)
        shift = (1.2 * math.sin(ph * 6), 0)
        shimmer, glow = 0.0, 0.0
        im = ImageEnhance.Color(im).enhance(0.35)
        im = ImageEnhance.Brightness(im).enhance(0.9)

    # scale + rotate about the centre
    work = im.resize((int(BASE * scale), int(BASE * scale)), Image.LANCZOS)
    work = work.rotate(rot, resample=Image.BICUBIC)
    canvas = Image.new("RGB", (BASE, BASE), (43, 22, 74))
    canvas.paste(work, (int((BASE - work.width) / 2 + shift[0]),
                        int((BASE - work.height) / 2 + shift[1])))

    # shimmer + glow
    mask = shimmer_layer(ph, shimmer)
    if mask is not None:
        light = Image.new("RGB", (BASE, BASE), (255, 226, 170))
        canvas = Image.composite(Image.blend(canvas, light, 0.35), canvas, mask)
    if glow > 0:
        halo = Image.new("RGB", (BASE, BASE), (150, 90, 220))
        g = Image.new("L", (BASE, BASE), 0)
        ImageDraw.Draw(g).ellipse([BASE * 0.06, BASE * 0.06, BASE * 0.94, BASE * 0.94],
                                  fill=int(255 * (0.5 + 0.5 * math.sin(ph)) * glow * 4))
        g = g.filter(ImageFilter.GaussianBlur(BASE * 0.10))
        canvas = Image.composite(Image.blend(canvas, halo, 0.5), canvas, g)

    if mood == "happy":
        d = ImageDraw.Draw(canvas)
        for k in range(9):
            ang = ph * 2 + k * (2 * math.pi / 9)
            r = BASE * (0.34 + 0.04 * math.sin(ph * 3 + k))
            sx, sy = BASE / 2 + math.cos(ang) * r, BASE / 2 + math.sin(ang) * r
            d.ellipse([sx - 2.5, sy - 2.5, sx + 2.5, sy + 2.5], fill=(255, 232, 170))

    return canvas


def main():
    still, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    scale = float(sys.argv[3]) if len(sys.argv) > 3 else 0.84
    base = make_stage(load(still), scale)
    for mood in MOODS:
        first = render(base, mood, 0.0)
        first.save(os.path.join(out, f"nm_avatar_{mood}.webp"), "WEBP", quality=90, method=6)
        fdir = f"/tmp/anim_{mood}"
        os.makedirs(fdir, exist_ok=True)
        for i in range(FRAMES):
            render(base, mood, i / FRAMES).save(f"{fdir}/f{i:03d}.png")
        mp4 = os.path.join(out, f"nm_motion_{mood}.mp4")
        subprocess.run([
            "ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS),
            "-i", f"{fdir}/f%03d.png", "-c:v", "libx264", "-profile:v", "baseline",
            "-pix_fmt", "yuv420p", "-crf", str(CRF[mood]), "-movflags", "+faststart", mp4,
        ], check=True)
        print(mood, os.path.getsize(mp4), "bytes")


if __name__ == "__main__":
    main()
