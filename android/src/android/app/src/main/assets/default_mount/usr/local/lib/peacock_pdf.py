#!/usr/bin/env python3
"""Arabic-correct PDFs inside the Peacock Mythos sandbox.

reportlab draws exactly the characters it is handed, left to right. Arabic
needs three things first, and without them a PDF comes out as disconnected
letters in the wrong order, or as empty boxes:

  1. the letters joined into their contextual forms  (arabic-reshaper)
  2. the line reordered right-to-left                (python-bidi)
  3. a font that actually carries Arabic glyphs      (Noto Naskh Arabic)

All three are installed in the sandbox image. Use this module instead of
calling reportlab directly:

    from peacock_pdf import write_pdf
    write_pdf("/var/minis/workspace/خطة.pdf",
              title="خطة الأسبوع",
              paragraphs=["أولًا: نراجع الأرقام.", "ثانيًا: نرسل التقرير."])

or from the shell:

    peacock-pdf --out /var/minis/workspace/report.pdf \\
        --title "تقرير المشروع" --text "الملخص: كل شيء على المسار." \\
        --text "Next step: send it to the client."

Mixed Arabic/English paragraphs are handled by the bidi pass; Latin-only
paragraphs stay left-aligned and use Helvetica.
"""

from __future__ import annotations

import argparse
import os
import sys

# Arabic block + presentation forms + the supplements that appear in real
# text (Arabic Supplement, Extended-A, and the two presentation-form blocks).
ARABIC_RANGES = (
    (0x0600, 0x06FF),
    (0x0750, 0x077F),
    (0x08A0, 0x08FF),
    (0xFB50, 0xFDFF),
    (0xFE70, 0xFEFF),
)

# First existing path wins. The env var overrides everything, which is how a
# test can point at a font outside the image.
FONT_ENV = "PEACOCK_PDF_FONT"
REGULAR_FONTS = (
    "/usr/share/fonts/noto/NotoNaskhArabic-Regular.ttf",
    "/usr/share/fonts/noto/NotoNaskhArabicUI-Regular.ttf",
    "/usr/share/fonts/TTF/NotoNaskhArabic-Regular.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",  # last resort: no Arabic glyphs
)
BOLD_FONTS = (
    "/usr/share/fonts/noto/NotoNaskhArabic-Bold.ttf",
    "/usr/share/fonts/noto/NotoNaskhArabicUI-Bold.ttf",
    "/usr/share/fonts/TTF/NotoNaskhArabic-Bold.ttf",
)

ARABIC_FONT = "PeacockArabic"
ARABIC_FONT_BOLD = "PeacockArabic-Bold"
LATIN_FONT = "PeacockLatin"
LATIN_FONT_ENV = "PEACOCK_PDF_LATIN_FONT"
LATIN_FONTS = (
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)
_registered: str | None = None
_latin_registered = False


def is_arabic_char(ch: str) -> bool:
    code = ord(ch)
    return any(low <= code <= high for low, high in ARABIC_RANGES)


def has_arabic(text: str | None) -> bool:
    """True when the string contains at least one Arabic character."""
    return any(is_arabic_char(ch) for ch in (text or ""))


def shape(text: str) -> str:
    """Join Arabic letters into their contextual forms and order the line RTL.

    This is the whole point of the module: feed its output to reportlab and
    Arabic reads correctly; feed raw Arabic and it does not.
    """
    if not text:
        return ""
    import arabic_reshaper
    from bidi.algorithm import get_display

    return get_display(arabic_reshaper.reshape(text))


def arabic_font() -> str:
    """Register (once) and return the Arabic font's reportlab name."""
    global _registered
    if _registered:
        return _registered
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    override = os.environ.get(FONT_ENV)
    candidates = (override,) if override else REGULAR_FONTS
    path = next((p for p in candidates if p and os.path.exists(p)), None)
    if not path:
        raise RuntimeError(
            "no Arabic font found in the sandbox; set "
            f"{FONT_ENV} to a .ttf that has Arabic glyphs"
        )
    pdfmetrics.registerFont(TTFont(ARABIC_FONT, path))
    bold = next((p for p in BOLD_FONTS if os.path.exists(p)), None)
    if bold:
        pdfmetrics.registerFont(TTFont(ARABIC_FONT_BOLD, bold))
    _registered = ARABIC_FONT
    return _registered


def _escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def latin_font() -> str | None:
    """Register DejaVu Sans as the Latin companion font; None if absent.

    Noto Naskh Arabic carries no Latin letters at all — a mixed line drawn
    entirely in it silently loses every English word. So a line is split into
    Arabic and non-Arabic runs and the non-Arabic ones are drawn in DejaVu.
    """
    global _latin_registered
    if _latin_registered:
        return LATIN_FONT
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    path = os.environ.get(LATIN_FONT_ENV) or next(
        (p for p in LATIN_FONTS if os.path.exists(p)), None
    )
    if not path:
        return None
    pdfmetrics.registerFont(TTFont(LATIN_FONT, path))
    _latin_registered = True
    return LATIN_FONT


def _markup(text: str, shaped: bool) -> str:
    """reportlab paragraph markup for one line.

    Order matters: reshape+bidi first (so the line is in visual order), then
    escape, then wrap the non-Arabic runs in the Latin font so English words
    inside an Arabic sentence still render.
    """
    if not text:
        return ""
    if not shaped:
        latin = latin_font()
        escaped = _escape(text)
        return f'<font name="{latin}">{escaped}</font>' if latin else escaped
    display = shape(text)
    latin = latin_font()
    if not latin:
        return _escape(display)
    out = []
    run = []
    run_is_arabic = None
    for ch in display:
        arabic_char = is_arabic_char(ch)
        if run_is_arabic is None or arabic_char == run_is_arabic:
            run.append(ch)
            run_is_arabic = arabic_char
            continue
        out.append(_run_markup("".join(run), run_is_arabic, latin))
        run = [ch]
        run_is_arabic = arabic_char
    if run:
        out.append(_run_markup("".join(run), bool(run_is_arabic), latin))
    return "".join(out)


def _run_markup(chunk: str, arabic: bool, latin: str) -> str:
    escaped = _escape(chunk)
    return escaped if arabic else f'<font name="{latin}">{escaped}</font>'


def write_pdf(
    path: str,
    title: str | None = None,
    paragraphs=(),
    rtl: bool | None = None,
    font_size: int = 11,
    page: str = "a4",
) -> str:
    """Write a PDF and return its path.

    rtl=None decides per document: Arabic anywhere means right-aligned text in
    an Arabic-capable font. Pass rtl=True/False to force one direction.
    """
    from reportlab.lib.enums import TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4, LETTER
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    paragraphs = [p for p in paragraphs if p is not None]
    arabic = has_arabic(title) or any(has_arabic(p) for p in paragraphs)
    if rtl is None:
        rtl = arabic
    font = arabic_font() if (arabic or rtl) else "Helvetica"
    body_style = ParagraphStyle(
        "body",
        fontName=font,
        fontSize=font_size,
        leading=font_size * 1.7,  # Arabic needs more leading than Latin
        alignment=TA_RIGHT if rtl else TA_LEFT,
    )
    title_style = ParagraphStyle(
        "title",
        parent=body_style,
        fontName=ARABIC_FONT_BOLD if (arabic or rtl) and _bold_available() else font,
        fontSize=font_size + 6,
        leading=(font_size + 6) * 1.6,
        spaceAfter=6 * mm,
    )

    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    doc = SimpleDocTemplate(
        path,
        pagesize=A4 if page.lower() == "a4" else LETTER,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=title or os.path.basename(path),
    )
    story = []
    if title:
        story.append(Paragraph(_markup(title, has_arabic(title)), title_style))
    for text in paragraphs:
        story.append(Paragraph(_markup(text, has_arabic(text)), body_style))
        story.append(Spacer(1, 3 * mm))
    doc.build(story)
    return path


def _bold_available() -> bool:
    from reportlab.pdfbase import pdfmetrics

    return ARABIC_FONT_BOLD in pdfmetrics.getRegisteredFontNames()


def _paragraphs_from_file(path: str):
    with open(path, "r", encoding="utf-8") as handle:
        return [line.rstrip("\n") for line in handle if line.strip()]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="peacock-pdf",
        description="Write a PDF with correct Arabic shaping, RTL order and an Arabic font.",
    )
    parser.add_argument("--out", required=True, help="PDF path to write")
    parser.add_argument("--title", help="Document title")
    parser.add_argument(
        "--text",
        action="append",
        default=[],
        help="A paragraph. Repeat for more; each --text is one paragraph.",
    )
    parser.add_argument("--file", help="Read paragraphs from a UTF-8 text file, one per line")
    parser.add_argument("--size", type=int, default=11, help="Body font size (default 11)")
    parser.add_argument("--page", default="a4", choices=["a4", "letter"])
    args = parser.parse_args(argv)

    paragraphs = list(args.text)
    if args.file:
        paragraphs.extend(_paragraphs_from_file(args.file))
    if not args.title and not paragraphs:
        parser.error("nothing to write: pass --title and/or --text/--file")

    try:
        out = write_pdf(
            args.out,
            title=args.title,
            paragraphs=paragraphs,
            font_size=args.size,
            page=args.page,
        )
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    size = os.path.getsize(out)
    print(f"{out} ({size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
