#!/usr/bin/env python3
"""Standalone office-documents script for the Peacock Mythos Android sandbox.

Same actions as the Python runtime's `documents` tool (peacockmythos/tools/documents.py),
packaged as a bundled-skill script because the Android app is native Kotlin and
never ships the Python tool layer. Run inside the Alpine sandbox:

    python3 /var/minis/skills/documents/scripts/documents.py '{"action":"create_docx","path":"report.docx","title":"...","paragraphs":["..."]}'

Relative paths resolve under /var/minis/workspace (the chat workspace, visible
in the app file browser with Share / Save-As / open-externally). Arabic text is
written right-to-left automatically; English left-to-right; both can mix.
"""

from __future__ import annotations

import json
import re
import sys
import zipfile
from pathlib import Path
from typing import Any

ARABIC = re.compile(r"[\u0600-\u06ff]")
MAX_ZIP_ENTRIES = 2000
MAX_ZIP_BYTES = 200 * 1024 * 1024


def is_arabic(text: str) -> bool:
    return bool(ARABIC.search(text or ""))


def _need(module: str, package: str) -> Any:
    try:
        return __import__(module)
    except ImportError as exc:
        raise RuntimeError(
            f"{package} is not installed; run the setup commands in the documents SKILL.md"
        ) from exc


def _pdf_text(path: Path) -> str:
    _need("pypdf", "pypdf")
    from pypdf import PdfReader

    return "\n".join((page.extract_text() or "") for page in PdfReader(str(path)).pages)


def _resolve(path: str, must_exist: bool = False) -> Path:
    workspace = Path("/var/minis/workspace")
    base = workspace if workspace.is_dir() else Path.cwd()
    target = Path(path)
    if not target.is_absolute():
        target = base / target
    target = target.resolve()
    if must_exist and not target.exists():
        raise FileNotFoundError(f"no such file: {target}")
    return target


class Documents:
    """Action dispatch mirroring peacockmythos.tools.documents.Documents._run."""

    def run(self, action: str, path: str, kw: dict[str, Any]) -> str:
        if action == "read":
            return self._read(_resolve(path, must_exist=True))
        if action == "unzip":
            src = _resolve(path, must_exist=True)
            dest = _resolve(kw.get("dest") or src.stem)
            return self._unzip(src, dest)
        target = _resolve(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        if action == "zip":
            sources = [_resolve(s, must_exist=True) for s in kw.get("sources") or []]
            if not sources:
                raise ValueError("zip needs sources")
            return self._zip(target, sources)
        if action in ("append_docx", "replace_docx", "add_slide", "set_cells"):
            target = _resolve(path, must_exist=True)
        handler = {
            "create_docx": self._create_docx,
            "create_pptx": self._create_pptx,
            "create_xlsx": self._create_xlsx,
            "create_pdf": self._create_pdf,
            "append_docx": self._append_docx,
            "replace_docx": self._replace_docx,
            "add_slide": self._add_slide,
            "set_cells": self._set_cells,
        }.get(action)
        if handler is None:
            raise ValueError(f"unknown action: {action}")
        handler(target, kw)
        return f"wrote {target} ({target.stat().st_size} bytes)"

    # ------------------------------------------------------------------ docx
    def _docx_paragraph(self, doc: Any, text: str, style: str | None = None,
                        rtl: bool | None = None) -> None:
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml.ns import qn

        para = doc.add_paragraph(style=style)
        run = para.add_run(text)
        if rtl if rtl is not None else is_arabic(text):
            para.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            p_pr = para._p.get_or_add_pPr()
            bidi = p_pr.makeelement(qn("w:bidi"), {})
            p_pr.append(bidi)
            r_pr = run._r.get_or_add_rPr()
            r_pr.append(r_pr.makeelement(qn("w:rtl"), {}))
            run.font.name = "Traditional Arabic"
            r_fonts = r_pr.find(qn("w:rFonts"))
            if r_fonts is not None:
                r_fonts.set(qn("w:cs"), "Traditional Arabic")

    def _create_docx(self, target: Path, kw: dict[str, Any]) -> None:
        _need("docx", "python-docx")
        from docx import Document

        doc = Document()
        if kw.get("title"):
            self._docx_paragraph(doc, str(kw["title"]), style="Title", rtl=kw.get("rtl"))
        for text in kw.get("paragraphs") or []:
            self._docx_paragraph(doc, str(text), rtl=kw.get("rtl"))
        doc.save(str(target))

    def _append_docx(self, target: Path, kw: dict[str, Any]) -> None:
        _need("docx", "python-docx")
        from docx import Document

        doc = Document(str(target))
        for text in kw.get("paragraphs") or []:
            self._docx_paragraph(doc, str(text), rtl=kw.get("rtl"))
        doc.save(str(target))

    def _replace_docx(self, target: Path, kw: dict[str, Any]) -> None:
        _need("docx", "python-docx")
        from docx import Document

        find, replace = str(kw.get("find", "")), str(kw.get("replace", ""))
        if not find:
            raise ValueError("replace_docx needs find")
        doc = Document(str(target))
        count = 0
        for para in doc.paragraphs:
            for run in para.runs:
                if find in run.text:
                    count += run.text.count(find)
                    run.text = run.text.replace(find, replace)
        doc.save(str(target))
        if count == 0:
            raise ValueError(f"text not found in {target.name}: {find!r}")

    # ------------------------------------------------------------------ pptx
    def _slide(self, prs: Any, title: str, bullets: list[str]) -> None:
        from pptx.enum.text import PP_ALIGN

        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = title
        frame = slide.placeholders[1].text_frame
        frame.clear()
        for i, bullet in enumerate(bullets or [""]):
            para = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
            para.text = str(bullet)
            if is_arabic(str(bullet)):
                para.alignment = PP_ALIGN.RIGHT

    def _create_pptx(self, target: Path, kw: dict[str, Any]) -> None:
        _need("pptx", "python-pptx")
        from pptx import Presentation

        prs = Presentation()
        slides = kw.get("slides") or [{"title": kw.get("title", ""), "bullets": kw.get("bullets") or []}]
        for slide in slides:
            self._slide(prs, str(slide.get("title", "")), list(slide.get("bullets") or []))
        prs.save(str(target))

    def _add_slide(self, target: Path, kw: dict[str, Any]) -> None:
        _need("pptx", "python-pptx")
        from pptx import Presentation

        prs = Presentation(str(target))
        self._slide(prs, str(kw.get("title", "")), list(kw.get("bullets") or []))
        prs.save(str(target))

    # ------------------------------------------------------------------ xlsx
    def _create_xlsx(self, target: Path, kw: dict[str, Any]) -> None:
        _need("openpyxl", "openpyxl")
        from openpyxl import Workbook
        from openpyxl.styles import Alignment

        wb = Workbook()
        wb.remove(wb.active)
        sheets = kw.get("sheets") or {"Sheet1": []}
        for name, rows in sheets.items():
            ws = wb.create_sheet(str(name)[:31])
            rtl = kw.get("rtl")
            if rtl is None:
                rtl = any(is_arabic(str(c)) for row in rows for c in row)
            ws.sheet_view.rightToLeft = bool(rtl)
            for row in rows:
                ws.append(list(row))
            if rtl:
                for row in ws.iter_rows():
                    for cell in row:
                        cell.alignment = Alignment(horizontal="right")
        wb.save(str(target))

    def _set_cells(self, target: Path, kw: dict[str, Any]) -> None:
        _need("openpyxl", "openpyxl")
        from openpyxl import load_workbook

        wb = load_workbook(str(target))
        ws = wb[kw["sheet"]] if kw.get("sheet") in wb.sheetnames else wb.active
        for ref, value in (kw.get("cells") or {}).items():
            ws[str(ref)] = value
        wb.save(str(target))

    # ------------------------------------------------------------------ pdf
    def _create_pdf(self, target: Path, kw: dict[str, Any]) -> None:
        _need("reportlab", "reportlab")
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import cm
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

        font = "Helvetica"
        for candidate in (
            "/usr/share/fonts/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/TTF/DejaVuSans.ttf",
        ):
            if Path(candidate).exists():
                pdfmetrics.registerFont(TTFont("DejaVu", candidate))
                font = "DejaVu"
                break

        def shape(text: str) -> str:
            text = text.replace("&", "&amp;").replace("<", "&lt;")
            if is_arabic(text):
                try:
                    import arabic_reshaper
                    from bidi.algorithm import get_display

                    return get_display(arabic_reshaper.reshape(text))
                except ImportError:
                    return text
            return text

        title_style = ParagraphStyle("t", fontName=font, fontSize=18, leading=24)
        body_style = ParagraphStyle("b", fontName=font, fontSize=12, leading=18)
        story: list[Any] = []
        if kw.get("title"):
            story += [Paragraph(shape(str(kw["title"])), title_style), Spacer(1, cm)]
        for text in kw.get("paragraphs") or []:
            story += [Paragraph(shape(str(text)), body_style), Spacer(1, 0.4 * cm)]
        SimpleDocTemplate(str(target), pagesize=A4).build(story)

    # ------------------------------------------------------------------ read / zip
    def _read(self, path: Path) -> str:
        suffix = path.suffix.lower()
        if suffix == ".pdf":
            return _pdf_text(path)
        if suffix == ".zip":
            with zipfile.ZipFile(path) as zf:
                lines = [f"{i.filename} ({i.file_size} bytes)" for i in zf.infolist()]
            return f"{path.name}: {len(lines)} entries\n" + "\n".join(lines[:500])
        if suffix == ".docx":
            _need("docx", "python-docx")
            from docx import Document

            return "\n".join(p.text for p in Document(str(path)).paragraphs)
        if suffix == ".pptx":
            _need("pptx", "python-pptx")
            from pptx import Presentation

            out = []
            for n, slide in enumerate(Presentation(str(path)).slides, 1):
                texts = [s.text for s in slide.shapes if getattr(s, "has_text_frame", False)]
                out.append(f"--- slide {n}\n" + "\n".join(t for t in texts if t))
            return "\n".join(out)
        if suffix == ".xlsx":
            _need("openpyxl", "openpyxl")
            from openpyxl import load_workbook

            wb = load_workbook(str(path), read_only=True, data_only=True)
            out = []
            for ws in wb.worksheets:
                out.append(f"--- sheet {ws.title}")
                for row in ws.iter_rows(values_only=True):
                    out.append("\t".join("" if c is None else str(c) for c in row))
            return "\n".join(out)[:60_000]
        raise ValueError(f"documents read does not handle {suffix or path.name}")

    def _zip(self, target: Path, sources: list[Path]) -> str:
        count = 0
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
            for src in sources:
                files = [src] if src.is_file() else sorted(p for p in src.rglob("*") if p.is_file())
                for file in files:
                    arc = file.name if src.is_file() else str(file.relative_to(src.parent))
                    zf.write(file, arc)
                    count += 1
        return f"wrote {target} ({count} files, {target.stat().st_size} bytes)"

    def _unzip(self, src: Path, dest: Path) -> str:
        dest.mkdir(parents=True, exist_ok=True)
        root = dest.resolve()
        names = []
        with zipfile.ZipFile(src) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ZIP_ENTRIES or sum(i.file_size for i in infos) > MAX_ZIP_BYTES:
                raise ValueError("archive is too large to extract safely")
            for info in infos:
                out = (root / info.filename).resolve()
                if out != root and root not in out.parents:
                    raise ValueError(f"unsafe path in archive: {info.filename}")
                zf.extract(info, root)
                names.append(info.filename)
        return f"extracted {len(names)} entries to {dest}:\n" + "\n".join(names[:200])


def main(argv: list[str]) -> int:
    raw = sys.stdin.read() if len(argv) < 2 or argv[1] == "-" else argv[1]
    args = json.loads(raw)
    action, path = str(args.pop("action", "")), str(args.pop("path", ""))
    if not action or not path:
        print("usage: documents.py '{\"action\":...,\"path\":...}'", file=sys.stderr)
        return 2
    try:
        print(Documents().run(action, path, args))
    except Exception as exc:  # noqa: BLE001 - reported to the model
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
