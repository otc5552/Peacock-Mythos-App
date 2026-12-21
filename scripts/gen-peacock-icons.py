#!/usr/bin/env python3
"""Peacock Mythos icons from his golden peacock on black.

The launcher icon is that bird on its black ground: the head, crest, neck and upper body, tight
enough to still read at 48 dp, with the crest inside the 66-of-108 safe zone so the circle,
squircle and rounded masks never clip it. Black is the background rather than a cut-out: it is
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

# head, crest, neck and upper body: the tail is what turns to mush at 48 dp
CROP = (650, 0, 1270, 620)


def bird(size: int) -> Image.Image:
    src = Image.open(PHOTO).convert("RGB")
    w, h = CROP[2] - CROP[0], CROP[3] - CROP[1]
    side = min(w, h)
    x0 = CROP[0] + (w - side) // 2
    y0 = CROP[1]
    return src.crop((x0, y0, x0 + side, y0 + side)).resize((size, size), Image.LANCZOS)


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
        (0, 0, img.size[0] * 4 - 1, img.size[1] * 4 - 1), radius=int(img.size[0] * 4 * ratio), fill=255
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

    for stale in ("ic_launcher_foreground_nm.xml", "ic_launcher_foreground_nm_dark.xml", "ic_launcher_monochrome.xml"):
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
            rounded(bird(px), 0.22).save(d / "ic_launcher.png")

    for name, px in (
        ("icon-192.png", 192),
        ("icon-512.png", 512),
        ("apple-touch-icon.png", 180),
        ("favicon-32.png", 32),
        ("favicon-48.png", 48),
    ):
        rounded(bird(px), 0.22).save(WEB / name)
    print("icons written from", PHOTO.name)


if __name__ == "__main__":
    main()
