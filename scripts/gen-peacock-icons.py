#!/usr/bin/env python3
"""Peacock Mythos icons from his own photograph.

The launcher icon is his golden peacock: the head and crest, cropped tight so it still reads
at 48 dp. The adaptive foreground keeps that crop inside the safe zone (66 of 108 dp), so the
circle, squircle and rounded-square masks Android and the launchers apply never cut the crest.

Writes the Android adaptive layers (drawable-nodpi bitmaps under the names the existing
mipmap-anydpi-v26 XMLs already point at), the legacy per-density launcher rasters, and the web
app's icons and favicons.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "android/src/android/app/src/main/res"
WEB = ROOT / "web/public"
PHOTO = Path("/downloads/1000109625-cf571e0c-eff89c77.jpg")

BG_TOP = (14, 58, 74)
BG_BOTTOM = (28, 92, 104)

# the head and crest, tight: the crest at the top, the beak at the right
HEAD_BOX = (183, 2, 307, 126)


def head_crop(size: int) -> Image.Image:
    """The head and crest, square, cropped tight enough to read at 48 dp."""
    src = Image.open(PHOTO).convert("RGB")
    box = HEAD_BOX
    w, h = box[2] - box[0], box[3] - box[1]
    side = min(w, h)
    x0 = box[0] + (w - side) // 2
    y0 = box[1]
    crop = src.crop((x0, y0, x0 + side, y0 + side))
    return crop.resize((size, size), Image.LANCZOS)


def head_disc(size: int, ring: int = 0) -> Image.Image:
    """The same crop as a disc, with an optional gold ring: a photo badge, not a pasted square."""
    crop = head_crop(size).convert("RGBA")
    mask = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    mask = mask.resize((size, size), Image.LANCZOS)
    crop.putalpha(mask)
    if ring:
        d = ImageDraw.Draw(crop)
        d.ellipse(
            (ring // 2, ring // 2, size - 1 - ring // 2, size - 1 - ring // 2),
            outline=(232, 176, 74, 255),
            width=ring,
        )
    return crop


def background(size: int) -> Image.Image:
    grad = Image.new("RGB", (1, size))
    for y in range(size):
        t = y / max(1, size - 1)
        grad.putpixel((0, y), tuple(round(a + (b - a) * t) for a, b in zip(BG_TOP, BG_BOTTOM)))
    return grad.resize((size, size))


def circular(img: Image.Image) -> Image.Image:
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).ellipse((0, 0, img.size[0] - 1, img.size[1] - 1), fill=255)
    out = img.convert("RGBA")
    out.putalpha(mask)
    return out


def rounded(img: Image.Image, radius_ratio: float = 0.22) -> Image.Image:
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, img.size[0] - 1, img.size[1] - 1), radius=int(img.size[0] * radius_ratio), fill=255
    )
    out = img.convert("RGBA")
    out.putalpha(mask)
    return out


def monochrome(size: int) -> Image.Image:
    """A flat glyph for Android 13 themed icons: the bird as a white silhouette on nothing."""
    crop = head_crop(size).convert("RGB")
    px = crop.load()
    mask = Image.new("L", crop.size, 0)
    mp = mask.load()
    for y in range(crop.size[1]):
        for x in range(crop.size[0]):
            r, g, b = px[x, y]
            # the bird is the warm, bright part of the frame; the sky behind it is cool
            if r > 110 and r > b + 25:
                mp[x, y] = 255
    mask = mask.filter(ImageFilter.GaussianBlur(max(1, size // 90)))
    out = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    out.putalpha(mask)
    return out


def composed(size: int, radius_ratio: float | None) -> Image.Image:
    """Background plus the bird, for the legacy (pre-adaptive) launcher icon."""
    bg = background(size)
    bird = head_disc(int(size * 0.74), ring=max(1, size // 24))
    pad = (size - bird.size[0]) // 2
    bg.paste(bird, (pad, pad), bird)
    return rounded(bg, radius_ratio) if radius_ratio is not None else bg


def main() -> None:
    # adaptive: 108 dp canvas, content inside the 66 dp safe circle
    canvas = 432
    fg = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    inner = int(canvas * 66 / 108)
    bird = head_disc(inner, ring=max(2, inner // 40))
    fg.paste(bird, ((canvas - inner) // 2, (canvas - inner) // 2), bird)
    nodpi = RES / "drawable-nodpi"
    nodpi.mkdir(parents=True, exist_ok=True)
    fg.save(nodpi / "ic_launcher_foreground_nm.png")
    fg.save(nodpi / "ic_launcher_foreground_nm_dark.png")
    monochrome(canvas).save(nodpi / "ic_launcher_monochrome.png")

    # the vectors the old mark used are gone: the same names are bitmaps now
    for stale in ("ic_launcher_foreground_nm.xml", "ic_launcher_foreground_nm_dark.xml", "ic_launcher_monochrome.xml"):
        p = RES / "drawable" / stale
        if p.exists():
            p.unlink()

    # legacy rasters, per density
    for folder, px in (
        ("mipmap-mdpi", 48),
        ("mipmap-hdpi", 72),
        ("mipmap-xhdpi", 96),
        ("mipmap-xxhdpi", 144),
        ("mipmap-xxxhdpi", 192),
    ):
        d = RES / folder
        d.mkdir(parents=True, exist_ok=True)
        composed(px, 0.22).save(d / "ic_launcher.png")
        for night in (d, RES / folder.replace("mipmap-", "mipmap-night-")):
            night.mkdir(parents=True, exist_ok=True)
            composed(px, 0.22).save(night / "ic_launcher.png")

    # the web app: tab icon, installed icon, apple touch
    for name, px in (("icon-192.png", 192), ("icon-512.png", 512), ("apple-touch-icon.png", 180), ("favicon-32.png", 32)):
        composed(px, 0.22).save(WEB / name)
    composed(48, 0.22).save(WEB / "favicon-48.png")
    print("icons written")


if __name__ == "__main__":
    main()
