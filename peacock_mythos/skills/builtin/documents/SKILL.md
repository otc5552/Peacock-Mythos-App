---
name: documents
description: Create, edit, read and export Word, PowerPoint, Excel and PDF files in Arabic or English, and compress or extract ZIP archives. Use when the user asks for a document, presentation, spreadsheet, PDF, or a compressed file.
channel: mixed
metadata:
  author: PeacockAI
  version: "1"
  - مستند
  - document
  - pdf
  - spreadsheet
triggers:
  - مستند
  - مستندات
  - عرض تقديمي
  - اكتبلي مستند
  - تقرير
  - سبريدشيت
  - جدول اكسيل
  - document
  - documents
  - slides
  - deck
  - spreadsheet
  - pdf
  - report
---

# Documents

Use the `documents` tool. Arabic text is written right-to-left automatically, English left-to-right, and both can mix in one file.

- Word: `create_docx` with title and paragraphs, `append_docx` to add, `replace_docx` to change text.
- PowerPoint: `create_pptx` with slides of title and bullets, `add_slide` to extend.
- Excel: `create_xlsx` with sheets of rows, `set_cells` to change values.
- PDF: `create_pdf` with title and paragraphs.
- Read any of them back with `read`, including a ZIP listing.
- Compress with `zip` (sources list), extract with `unzip`.

After creating or exporting a file, tell the user its exact workspace path and size so it can be shared or downloaded. Read a file back before claiming its contents are correct.
