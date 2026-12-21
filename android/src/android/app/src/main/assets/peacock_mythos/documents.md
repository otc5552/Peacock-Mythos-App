---
name: documents
description: Create, edit, read and export Word, PowerPoint, Excel and PDF files in Arabic or English, and compress or extract ZIP archives. Use when the user asks for a document, presentation, spreadsheet, PDF, or a compressed file.
metadata:
  version: "1.0.0"
---

# Documents

The office libraries are already installed in the sandbox. Use:

    peacock-documents '<JSON>'
    peacock-pdf --out <path> --title "..." --text "..."   (Arabic-correct PDF)

JSON is {"action": ..., "path": ..., ...}; relative paths land in
/var/minis/workspace/. Actions: create_docx / append_docx / replace_docx,
create_pptx / add_slide, create_xlsx / set_cells, create_pdf, read
(including ZIP listing), zip (sources list), unzip. Arabic is written
right-to-left automatically, English left-to-right, both can mix.
For long or quote-heavy JSON, file_write it to /tmp/args.json and run
`peacock-documents - < /tmp/args.json`.

After creating a file, read it back to verify, then open it for the user
with minis-open so they can preview, share or save it to Downloads.
