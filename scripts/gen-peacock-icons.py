#!/usr/bin/env python3
"""Peacock Mythos icons from his golden peacock on black.

The launcher icon is the whole bird on its black ground: crest, body, the sweeping tail and the
perch it stands on, scaled so every visible pixel stays inside the circle a launcher masks to,
with the smallest margin that circle allows. Black is the background rather than a cut-out: it is
already in the picture, it reads clean at small size, and a circular mask on black looks
deliberate rather than broken.

Writes the Android adaptive layers as bitmaps under the names the existing mipmap-anydpi-v26
XMLs already point at, the legacy per-density launcher rasters, and the web app's icons.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "android/src/android/app/src/main/res"
WEB = ROOT / "web/public"
PHOTO = Path("/downloads/1000115411-08b37fa5-c80992c3.jpg")

# a launcher draws the adaptive canvas (108 dp) and masks it to a 72 dp circle, so the circle is
# 2/3 of the canvas and the art has to fit inside it
SAFE_CIRCLE = 72 / 108
# what a plain rounded-square icon can carry: the bird is tall and narrow, so its corners never
# reach the rounded ones
ROUND_FILL = 0.86
# the maskable PWA icon keeps its art inside 80% of the square
MASKABLE = 0.70
_THRESHOLD = 25
_art = None
_radius = None


def art_square():
    """The whole bird, tail and perch, centred on its black ground in a square of its own size."""
    global _art
    if _art is None:
        src = Image.open(PHOTO).convert("RGB")
        x0, y0, x1, y1 = src.convert("L").point(lambda v: 255 if v > _THRESHOLD else 0).getbbox()
        side = max(x1 - x0, y1 - y0)
        sq = Image.new("RGB", (side, side), (0, 0, 0))
        sq.paste(src, (int(round(side / 2 - (x0 + x1) / 2)), int(round(side / 2 - (y0 + y1) / 2))))
        _art = sq
    return _art


def content_radius():
    """Furthest visible pixel from the square's centre, as a fraction of its side."""
    global _radius
    if _radius is None:
        try:
            import numpy as np
        except ImportError:  # conservative: the bounding box's corner
            return 0.75
        sq = art_square()
        a = np.asarray(sq.convert("L")).astype(int)
        ys, xs = (a > _THRESHOLD).nonzero()
        c = (sq.size[0] - 1) / 2
        _radius = float(np.hypot(xs - c, ys - c).max() / sq.size[0])
    return _radius


def bird(size, fill=SAFE_CIRCLE):
    """The whole bird on black, scaled so its furthest pixel sits at `fill` of the square."""
    sq = art_square()
    side = int(round((fill * size / 2) / content_radius()))
    art = sq.resize((side, side), Image.LANCZOS)
    out = Image.new("RGB", (size, size), (0, 0, 0))
    out.paste(art, ((size - side) // 2, (size - side) // 2))
    return out


def monochrome(size: int) -> Image.Image:
    """Android 13 themed icons: the bird as a white silhouette, easy against the black ground."""
    crop = bird(size).convert("L")
    mask = crop.point(lambda v: 255 if v > 42 else 0)
    mask = mask.filter(ImageFilter.GaussianBlur(max(1, size // 120)))
    out = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    out.putalpha(mask)
    return out


def rounded(img: Image.Image, ratio: float = 0.22) -> Image.Image:
    mask = Image.new("L", (img.size[0] * 4, img.size[1] * 4), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, img.size[0] * 4 - 1, img.size[1] * 4 - 1),
        radius=int(img.size[0] * 4 * ratio),
        fill=255,
    )
    mask = mask.resize(img.size, Image.LANCZOS)
    out = img.convert("RGBA")
    out.putalpha(mask)
    return out


def main() -> None:
    canvas = 432
    nodpi = RES / "drawable-nodpi"
    nodpi.mkdir(parents=True, exist_ok=True)
    # a little headroom: the art fills 88% of the canvas, so the crest sits clear of the edge
    # whichever mask the launcher applies
    fg = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    inner = int(canvas * 0.88)
    art = bird(inner).convert("RGBA")
    fg.paste(art, ((canvas - inner) // 2, (canvas - inner) // 2))
    fg.save(nodpi / "ic_launcher_foreground_nm.png")
    fg.save(nodpi / "ic_launcher_foreground_nm_dark.png")
    monochrome(canvas).save(nodpi / "ic_launcher_monochrome.png")

    for stale in (
        "ic_launcher_foreground_nm.xml",
        "ic_launcher_foreground_nm_dark.xml",
        "ic_launcher_monochrome.xml",
    ):
        p = RES / "drawable" / stale
        if p.exists():
            p.unlink()

    for folder, px in (
        ("mipmap-mdpi", 48),
        ("mipmap-hdpi", 72),
        ("mipmap-xhdpi", 96),
        ("mipmap-xxhdpi", 144),
        ("mipmap-xxxhdpi", 192),
    ):
        for name in (folder, folder.replace("mipmap-", "mipmap-night-")):
            d = RES / name
            d.mkdir(parents=True, exist_ok=True)
            rounded(bird(px, ROUND_FILL), 0.22).save(d / "ic_launcher.png")

    for name, px, fill in (
        ("icon-192.png", 192, MASKABLE),
        ("icon-512.png", 512, MASKABLE),
        ("apple-touch-icon.png", 180, ROUND_FILL),
        ("favicon-32.png", 32, 0.88),
        ("favicon-48.png", 48, 0.88),
    ):
        rounded(bird(px, fill), 0.22).save(WEB / name)
    print("icons written from", PHOTO.name)


if __name__ == "__main__":
    main()
