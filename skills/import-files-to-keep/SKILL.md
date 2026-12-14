---
name: import-files-to-keep
description: >-
  Imports Markdown notes, text files, documents (DOCX, ODT, RTF, EPUB, PPTX,
  XLSX), PDFs, HTML/XML, emails (EML), and structured data files (CSV, TSV,
  JSON, YAML, TOML) into Google Keep with preview, frontmatter metadata,
  checklist detection, and automatic 18,500-character chunking.
---

# Import Local Files into Google Keep

Use this workflow when the user wants to bring local files or folders into Google Keep.

## Supported vs. Unsupported Formats

- **Supported text-extractable formats:** `.md`, `.markdown`, `.txt`, `.rst`, `.org`, `.log`, `.docx`, `.odt`, `.rtf`, `.epub`, `.pptx`, `.xlsx`, `.pdf`, `.html`, `.htm`, `.xml`, `.eml`, `.csv`, `.tsv`, `.json`, `.yaml`, `.yml`, `.toml`.
- **Unsupported binary attachments:** Images (`.png`, `.jpg`, `.gif`, `.webp`, `.svg`, `.heic`), audio, video, and archives (`.zip`, `.tar`, `.gz`). Google Keep APIs do not support direct binary uploads here; advise the user to upload binaries to Google Drive and paste the link into a Keep note instead.

## Step-by-Step Workflow

1. **Check Prerequisites & Allowlist:**
   - Ensure the target path lies within `KEEP_ALLOWED_DIRS` (use `doctor_check` if unsure which folders are allowlisted). If the file is outside, guide the user to update `KEEP_ALLOWED_DIRS` in plugin settings rather than copying files unexpectedly.
   - Note that writing to Google Keep requires `KEEP_BACKEND` to be `gkeepapi` or `workspace_api` (`takeout_local` is read-only).
2. **Always Preview First:**
   - For a single file, call `preview_file_import(file_path=..., markdown_mode="clean_text", as_checklist=..., title_override=..., labels=...)`.
   - For a folder import, **always** call `import_folder_to_keep(dir_path=..., dry_run=True)` first to review the file list, skipped unsupported files, and total note count.
3. **Confirm Ambiguous or Multi-Part Imports:**
   - Review the preview's `title`, `labels`, `checklist_items`, `chunk_count`, and any `warnings` (such as scanned image PDFs returning empty text).
   - If `chunk_count > 1` (text exceeds `18,500` characters) or a folder contains multiple files, summarize the split `(Part i/n)` plan and confirm with the user before calling `import_file_to_keep` or `import_folder_to_keep(dry_run=False)`.
4. **Execute Import & Report Results:**
   - Call `import_file_to_keep` (or `import_folder_to_keep(dry_run=False)`).
   - Report the created Keep note title(s), `note_id`(s), applied labels, `chunk_count`, and any parser warnings.
