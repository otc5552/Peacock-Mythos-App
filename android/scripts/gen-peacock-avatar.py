#!/usr/bin/env python3
"""Draw the Peacock Mythos face: a peacock feather fan, animated per mood.

Everything is drawn at S x the final size and downsampled, so the edges are smooth.

Outputs, all deterministic from this file:
  res/peacock-out/nm_avatar_<mood>.webp   five stills (the header fallback)
  res/peacock-out/nm_motion_<mood>.mp4    five clips, 4 s, 24 fps, H.264, seamless loop
  peacock-preview/*.png                   frames for review

Copy the outputs over res/drawable-nodpi/nm_avatar_<mood>.webp and res/raw/nm_motion_<mood>.mp4.
"""
import math, os, subprocess
from PIL import Image, ImageDraw, ImageFilter

BASE = 512          # final size
S = 2               # supersample factor
W = H = BASE * S
FPS = 24
SECONDS = 4
FRAMES = FPS * SECONDS

PURPLE_DARK = (43, 22, 74)
PURPLE_MID = (78, 46, 128)
PURPLE_LIGHT = (128, 84, 190)
GOLD = (240, 190, 78)
GOLD_LIGHT = (255, 222, 145)
TEAL = (16, 138, 148)
TEAL_DARK = (8, 74, 92)
INK = (22, 10, 36)

MOODS = ["idle", "working", "waiting", "happy", "error"]


def backdrop():
    img = Image.new("RGBA", (W, H), PURPLE_DARK + (255,))
    d = ImageDraw.Draw(img)
    steps = 96
    for i in range(steps, 0, -1):
        t = i / steps
        r = t * H * 0.95
        col = (
            int(PURPLE_DARK[0] + (PURPLE_LIGHT[0] - PURPLE_DARK[0]) * (1 - t) ** 1.4),
            int(PURPLE_DARK[1] + (PURPLE_LIGHT[1] - PURPLE_DARK[1]) * (1 - t) ** 1.4),
            int(PURPLE_DARK[2] + (PURPLE_LIGHT[2] - PURPLE_DARK[2]) * (1 - t) ** 1.4),
            255,
        )
        cy = H * 0.62
        d.ellipse([W / 2 - r, cy - r, W / 2 + r, cy + r], fill=col)
    return img


def lerp(c1, c2, t):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))


def feather(d, ox, oy, angle, length, width, sway, gold_mix, dim=False):
    a = math.radians(angle)
    ex = ox + math.sin(a) * length
    ey = oy - math.cos(a) * length
    steps = 60
    for i in range(steps):
        t = i / (steps - 1)
        # gentle S-curve so the plume reads as a feather, not a stick
        bend = math.sin(t * math.pi) * sway * 0.9
        px = ox + (ex - ox) * t + math.cos(a) * bend
        py = oy + (ey - oy) * t + math.sin(a) * bend
        w = width * math.sin(math.pi * min(1.0, 0.08 + t * 0.94)) ** 0.55
        w *= 1 - max(0.0, (t - 0.80) / 0.20) ** 0.7  # taper the tip so no spike past the eyespot
        if w <= 0.6:
            continue
        mix = min(1.0, gold_mix + t ** 1.6 * 0.9)
        if mix < 0.55:
            col = lerp(TEAL_DARK, TEAL, mix / 0.55)
        else:
            col = lerp(TEAL, GOLD, (mix - 0.55) / 0.45)
        if dim:
            col = lerp(col, (120, 120, 130), 0.55)
        d.ellipse([px - w, py - w, px + w, py + w], fill=col + (255,))
    # eyespot near the tip
    cx = ox + (ex - ox) * 0.82 + math.cos(a) * sway * 0.35
    cy = oy + (ey - oy) * 0.82
    rings = ((27, TEAL_DARK), (21, TEAL), (14, PURPLE_LIGHT), (8, GOLD_LIGHT), (3.6, INK))
    for r, col in rings:
        r *= S
        if dim:
            col = lerp(col, (110, 110, 125), 0.6)
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col + (255,))


def body(d, ox, oy, bob, scale, dim=False):
    s = scale * S
    oy += bob * S
    gold = GOLD if not dim else (150, 148, 160)
    gold_l = GOLD_LIGHT if not dim else (180, 178, 190)
    # body
    d.ellipse([ox - 30 * s, oy - 40 * s, ox + 30 * s, oy + 16 * s], fill=gold + (255,))
    # neck
    d.polygon([(ox - 11 * s, oy - 26 * s), (ox + 11 * s, oy - 26 * s),
               (ox + 9 * s, oy - 88 * s), (ox - 9 * s, oy - 88 * s)], fill=gold + (255,))
    # head
    d.ellipse([ox - 20 * s, oy - 118 * s, ox + 20 * s, oy - 78 * s], fill=gold_l + (255,))
    # beak
    d.polygon([(ox + 18 * s, oy - 102 * s), (ox + 36 * s, oy - 95 * s), (ox + 18 * s, oy - 88 * s)],
              fill=(216, 124, 46, 255))
    # eye
    d.ellipse([ox + 3 * s, oy - 106 * s, ox + 12 * s, oy - 97 * s], fill=INK + (255,))
    # crest
    for ang in (-22, 0, 22):
        a = math.radians(ang)
        tipx = ox + math.sin(a) * 42 * s
        tipy = oy - 116 * s - math.cos(a) * 42 * s
        d.line([(ox, oy - 114 * s), (tipx, tipy)],
               fill=(TEAL if not dim else (120, 130, 140)) + (255,), width=max(1, int(2 * s)))
        d.ellipse([tipx - 5 * s, tipy - 5 * s, tipx + 5 * s, tipy + 5 * s], fill=gold + (255,))


def frame(mood, t):
    ph = 2 * math.pi * t
    img = backdrop()
    d = ImageDraw.Draw(img, "RGBA")
    ox, oy = W / 2, H - 96 * S

    if mood == "idle":
        sway, bob, scale, tilt = 10 * math.sin(ph), 2 * math.sin(ph), 1.0, 0.0
        gold_mix, n, spread, dim = 0.22, 17, 84, False
    elif mood == "working":
        sway, bob, scale, tilt = 6 * math.sin(ph * 2), 4 * math.sin(ph * 2), 1.03, 0.0
        gold_mix, n, spread, dim = 0.34, 17, 88, False
    elif mood == "waiting":
        sway, bob, scale, tilt = 5 * math.sin(ph), 1 * math.sin(ph), 0.98, 3.0 * math.sin(ph)
        gold_mix, n, spread, dim = 0.16, 15, 80, False
    elif mood == "happy":
        pop = 1 + 0.06 * abs(math.sin(ph * 2))
        sway, bob, scale, tilt = 13 * math.sin(ph * 2), -4 * abs(math.sin(ph * 2)), pop, 0.0
        gold_mix, n, spread, dim = 0.5, 19, 94, False
    else:
        sway, bob, scale, tilt = 3 * math.sin(ph * 6), 0, 0.96, 0.0
        gold_mix, n, spread, dim = 0.05, 15, 78, True

    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer, "RGBA")
    half = (n - 1) / 2
    for i in range(n):
        ang = (i - half) * (spread / half) + tilt
        length = (300 - abs(i - half) * 9) * (1 + 0.02 * math.sin(ph + i * 0.4)) * S
        feather(ld, ox, oy, ang, length, 15 * S, sway * (1 - abs(i - half) / (half + 3)) * S, gold_mix, dim)
    body(ld, ox, oy, bob, scale, dim)

    if mood == "happy":
        for k in range(8):
            ang = ph * 2 + k * (2 * math.pi / 8)
            r = (168 + 24 * math.sin(ph * 3 + k)) * S
            sx, sy = ox + math.cos(ang) * r, oy - 190 * S + math.sin(ang) * r * 0.7
            rr = 4 * S
            ld.ellipse([sx - rr, sy - rr, sx + rr, sy + rr], fill=GOLD_LIGHT + (210,))
    if mood == "waiting":
        r = (120 + 6 * math.sin(ph * 2)) * S
        ld.arc([ox - r, oy - 150 * S - r, ox + r, oy - 150 * S + r], 200, 340,
               fill=GOLD_LIGHT + (170,), width=max(1, int(3 * S)))

    img = Image.alpha_composite(img, layer.filter(ImageFilter.GaussianBlur(0.5 * S)))
    return img.resize((BASE, BASE), Image.LANCZOS)


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    out = os.path.join(here, "..", "..", "..", "peacock-preview")
    raw = os.path.join(here, "..", "src", "android", "app", "src", "main", "res", "peacock-out")
    os.makedirs(out, exist_ok=True)
    os.makedirs(raw, exist_ok=True)
    for mood in MOODS:
        still = frame(mood, 0.0)
        still.save(f"{raw}/nm_avatar_{mood}.webp", "WEBP", quality=92, method=6)
        still.save(f"{out}/still_{mood}.png")
        fdir = os.path.join("/tmp", f"frames_{mood}")
        os.makedirs(fdir, exist_ok=True)
        for i in range(FRAMES):
            frame(mood, i / FRAMES).convert("RGB").save(f"{fdir}/f{i:03d}.png")
        mp4 = f"{raw}/nm_motion_{mood}.mp4"
        subprocess.run([
            "ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS),
            "-i", f"{fdir}/f%03d.png", "-c:v", "libx264", "-profile:v", "baseline",
            "-pix_fmt", "yuv420p", "-crf", "23", "-movflags", "+faststart", mp4,
        ], check=True)
        print("wrote", os.path.basename(mp4), os.path.getsize(mp4), "bytes")
    print("done")


if __name__ == "__main__":
    main()
