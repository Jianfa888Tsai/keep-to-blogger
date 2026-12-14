"""Local file parsers and character-boundary chunker for Google Keep ingestion."""

from __future__ import annotations

import csv
import email
import email.policy
import json
import posixpath
import re
import tomllib
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import frontmatter
import openpyxl
import yaml
from bs4 import BeautifulSoup
from docx import Document
from pptx import Presentation
from pypdf import PdfReader
from striprtf.striprtf import rtf_to_text

MARKDOWN_EXTENSIONS = {".md", ".markdown"}
PLAIN_TEXT_EXTENSIONS = {".txt", ".rst", ".org", ".log"}

SUPPORTED_EXTENSIONS = (
    MARKDOWN_EXTENSIONS
    | PLAIN_TEXT_EXTENSIONS
    | {
        ".docx",
        ".odt",
        ".rtf",
        ".epub",
        ".pptx",
        ".xlsx",
        ".pdf",
        ".html",
        ".htm",
        ".xml",
        ".eml",
        ".csv",
        ".tsv",
        ".json",
        ".yaml",
        ".yml",
        ".toml",
    }
)

BINARY_GUIDANCE_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".svg",
    ".heic",
    ".ico",
    ".bmp",
    ".tiff",
    ".mp3",
    ".wav",
    ".m4a",
    ".ogg",
    ".flac",
    ".mp4",
    ".mov",
    ".avi",
    ".mkv",
    ".zip",
    ".tar",
    ".gz",
    ".7z",
    ".rar",
    ".exe",
    ".dmg",
    ".bin",
}

_CHECKLIST_RE = re.compile(r"^\s*[-*+]\s+\[(?P<state>[ xX])\]\s+(?P<item>.+?)\s*$")
_H1_RE = re.compile(r"^\s*#\s+(?P<title>.+?)\s*$")
_HEADING_RE = re.compile(r"^\s*#{1,6}\s+(.*)$")
_IMAGE_MD_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
_LINK_MD_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_BOLD_STAR_RE = re.compile(r"\*\*(.+?)\*\*")
_BOLD_UNDER_RE = re.compile(r"__(.+?)__")
_ITALIC_STAR_RE = re.compile(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)")
_ITALIC_UNDER_RE = re.compile(r"(?<!_)_(?!_)(.+?)(?<!_)_(?!_)")
_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_BLOCKQUOTE_RE = re.compile(r"^\s*>\s?")


@dataclass
class ParsedDocument:
    """Normalized representation of a local file ready for Google Keep."""

    source_path: str
    file_type: str
    title: str
    chunks: list[str]
    checklist_items: list[tuple[str, bool]] | None
    labels: list[str]
    total_chars: int
    markdown_mode: str
    warnings: list[str] = field(default_factory=list)


def format_chunk_title(
    title: str,
    index: int,
    total: int,
    max_title_chars: int = 900,
) -> str:
    """Format a note title, adding (Part i/n) when split across multiple notes."""
    clean_title = " ".join(title.split()).strip() or "Untitled Note"
    suffix = f" (Part {index}/{total})" if total > 1 else ""
    max_base = max(1, max_title_chars - len(suffix))
    if len(clean_title) > max_base:
        clean_title = clean_title[: max(1, max_base - 3)].rstrip() + "..."
    return f"{clean_title}{suffix}"


def _find_split_index(segment: str, max_chars: int) -> int:
    if len(segment) <= max_chars:
        return len(segment)

    min_preferred = max(1, max_chars // 2)
    for sep in ("\n\n", "\n", " "):
        idx = segment.rfind(sep, 0, max_chars + 1)
        if idx >= min_preferred:
            return idx + len(sep)
    return max_chars


def chunk_text(text: str, max_chars: int = 18500) -> list[str]:
    """Split text into chunks no longer than max_chars, preferring paragraph boundaries."""
    if max_chars <= 0:
        raise ValueError("max_chars must be positive.")

    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return [""]

    if len(normalized) <= max_chars:
        return [normalized]

    chunks: list[str] = []
    remaining = normalized
    while remaining:
        if len(remaining) <= max_chars:
            chunks.append(remaining)
            break
        split_at = _find_split_index(remaining, max_chars)
        piece = remaining[:split_at].rstrip()
        if not piece:
            piece = remaining[:max_chars]
            split_at = max_chars
        chunks.append(piece)
        remaining = remaining[split_at:].lstrip()

    return chunks or [""]


def _dedupe_labels(raw_labels: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for raw in raw_labels:
        clean = str(raw).strip()
        if clean and clean.lower() not in seen:
            seen.add(clean.lower())
            result.append(clean)
    return result


def _extract_frontmatter_labels(metadata: dict[str, Any]) -> list[str]:
    collected: list[str] = []
    for key in ("labels", "tags"):
        value = metadata.get(key)
        if isinstance(value, str):
            collected.extend([part.strip() for part in value.split(",") if part.strip()])
        elif isinstance(value, (list, tuple)):
            collected.extend([str(item).strip() for item in value if str(item).strip()])
    return collected


def _clean_markdown_line(line: str) -> str:
    stripped = line.rstrip()
    if stripped.strip().startswith("```"):
        return ""
    stripped = _BLOCKQUOTE_RE.sub("", stripped)
    heading_match = _HEADING_RE.match(stripped)
    if heading_match:
        stripped = heading_match.group(1).strip()
    stripped = _IMAGE_MD_RE.sub(
        lambda m: f"[Image: {m.group(1) or 'Attachment'}] ({m.group(2)})",
        stripped,
    )
    stripped = _LINK_MD_RE.sub(r"\1 (\2)", stripped)
    stripped = _BOLD_STAR_RE.sub(r"\1", stripped)
    stripped = _BOLD_UNDER_RE.sub(r"\1", stripped)
    stripped = _ITALIC_STAR_RE.sub(r"\1", stripped)
    stripped = _ITALIC_UNDER_RE.sub(r"\1", stripped)
    stripped = _INLINE_CODE_RE.sub(r"\1", stripped)
    return stripped


def _markdown_to_clean_text(body: str) -> str:
    cleaned_lines = [_clean_markdown_line(line) for line in body.splitlines()]
    text = "\n".join(cleaned_lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _extract_markdown_checklist(
    body: str,
    require_all_lines: bool,
) -> list[tuple[str, bool]] | None:
    items: list[tuple[str, bool]] = []
    non_empty_lines = [line for line in body.splitlines() if line.strip()]
    if not non_empty_lines:
        return None

    for line in non_empty_lines:
        match = _CHECKLIST_RE.match(line)
        if match:
            checked = match.group("state").lower() == "x"
            text = _clean_markdown_line(match.group("item"))
            if text:
                items.append((text, checked))
        elif require_all_lines:
            return None

    return items or None


def _parse_markdown(
    path: Path,
    markdown_mode: str,
    as_checklist: bool,
    title_override: str | None,
    extra_labels: list[str],
    max_chars: int,
) -> ParsedDocument:
    mode = markdown_mode.strip().lower()
    if mode not in {"clean_text", "raw_markdown"}:
        raise ValueError(
            f"Unsupported markdown_mode '{markdown_mode}'. Use 'clean_text' or 'raw_markdown'."
        )

    post = frontmatter.load(str(path), encoding="utf-8")
    metadata = dict(post.metadata or {})
    raw_body = post.content.replace("\r\n", "\n").replace("\r", "\n").strip()

    labels = _dedupe_labels(_extract_frontmatter_labels(metadata) + extra_labels)

    first_h1_title: str | None = None
    body_without_first_h1 = raw_body
    lines = raw_body.splitlines()
    for idx, line in enumerate(lines):
        if not line.strip():
            continue
        h1_match = _H1_RE.match(line)
        if h1_match:
            first_h1_title = h1_match.group("title").strip()
            remaining_lines = lines[:idx] + lines[idx + 1 :]
            body_without_first_h1 = "\n".join(remaining_lines).strip()
        break

    title = (
        (title_override.strip() if title_override else "")
        or str(metadata.get("title", "")).strip()
        or first_h1_title
        or path.stem
    )

    body_for_check = body_without_first_h1 if first_h1_title else raw_body

    checklist_items: list[tuple[str, bool]] | None = None
    if as_checklist:
        checklist_items = _extract_markdown_checklist(body_for_check, require_all_lines=False)
        if checklist_items is None:
            fallback_lines = [
                _clean_markdown_line(line)
                for line in body_for_check.splitlines()
                if line.strip()
            ]
            checklist_items = [(line, False) for line in fallback_lines if line] or None
    elif mode == "clean_text":
        checklist_items = _extract_markdown_checklist(body_for_check, require_all_lines=True)

    final_body = raw_body if mode == "raw_markdown" else _markdown_to_clean_text(body_for_check)
    chunks = chunk_text(final_body, max_chars=max_chars)
    return ParsedDocument(
        source_path=str(path),
        file_type="markdown",
        title=title,
        chunks=chunks,
        checklist_items=checklist_items,
        labels=labels,
        total_chars=len(final_body),
        markdown_mode=mode,
    )


def _html_string_to_text(raw_html: str) -> tuple[str | None, str]:
    soup = BeautifulSoup(raw_html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    html_title = soup.title.get_text(" ", strip=True) if soup.title else None
    text = soup.get_text("\n", strip=True)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return html_title, text


def _parse_plain_text(path: Path) -> tuple[str | None, str, list[str]]:
    return None, path.read_text(encoding="utf-8", errors="replace").strip(), []


def _parse_docx(path: Path) -> tuple[str | None, str, list[str]]:
    doc = Document(str(path))
    parts: list[str] = []
    for paragraph in doc.paragraphs:
        text = paragraph.text.strip()
        if text:
            parts.append(text)
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return None, "\n\n".join(parts).strip(), []


def _parse_odt(path: Path) -> tuple[str | None, str, list[str]]:
    with zipfile.ZipFile(str(path), "r") as zf:
        if "content.xml" not in zf.namelist():
            return None, "", ["ODT archive is missing content.xml."]
        root = ET.fromstring(zf.read("content.xml"))

    paragraphs: list[str] = []
    for elem in root.iter():
        local_name = elem.tag.rsplit("}", 1)[-1]
        if local_name in {"h", "p"}:
            text = " ".join("".join(elem.itertext()).split()).strip()
            if text:
                paragraphs.append(text)
    return None, "\n\n".join(paragraphs).strip(), []


def _parse_rtf(path: Path) -> tuple[str | None, str, list[str]]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    text = rtf_to_text(raw, errors="replace").strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    return None, text, []


def _parse_epub(path: Path) -> tuple[str | None, str, list[str]]:
    inferred_title: str | None = None
    sections: list[str] = []
    warnings: list[str] = []

    with zipfile.ZipFile(str(path), "r") as zf:
        names = set(zf.namelist())
        spine_paths: list[str] = []

        if "META-INF/container.xml" in names:
            try:
                container = ET.fromstring(zf.read("META-INF/container.xml"))
                rootfile = next(
                    (el for el in container.iter() if el.tag.endswith("}rootfile") or el.tag == "rootfile"),
                    None,
                )
                opf_path = rootfile.attrib.get("full-path", "") if rootfile is not None else ""
                if opf_path and opf_path in names:
                    opf_dir = posixpath.dirname(opf_path)
                    opf_root = ET.fromstring(zf.read(opf_path))

                    for el in opf_root.iter():
                        if el.tag.rsplit("}", 1)[-1] == "title" and (el.text or "").strip():
                            inferred_title = el.text.strip()
                            break

                    manifest: dict[str, str] = {}
                    for item in opf_root.iter():
                        if item.tag.rsplit("}", 1)[-1] == "item":
                            item_id = item.attrib.get("id", "")
                            href = item.attrib.get("href", "")
                            if item_id and href:
                                full_href = posixpath.normpath(
                                    posixpath.join(opf_dir, href) if opf_dir else href
                                )
                                manifest[item_id] = full_href

                    for ref in opf_root.iter():
                        if ref.tag.rsplit("}", 1)[-1] == "itemref":
                            idref = ref.attrib.get("idref", "")
                            target = manifest.get(idref)
                            if target and target in names:
                                spine_paths.append(target)
            except ET.ParseError:
                warnings.append("EPUB container/OPF metadata could not be parsed cleanly; fell back to HTML scan.")

        if not spine_paths:
            spine_paths = sorted(
                name
                for name in names
                if name.lower().endswith((".xhtml", ".html", ".htm"))
            )

        for member in spine_paths:
            raw_chapter = zf.read(member).decode("utf-8", errors="replace")
            _, chapter_text = _html_string_to_text(raw_chapter)
            if chapter_text:
                sections.append(chapter_text)

    if not sections:
        warnings.append("No readable text chapters found inside EPUB archive.")
    return inferred_title, "\n\n".join(sections).strip(), warnings


def _parse_pptx(path: Path) -> tuple[str | None, str, list[str]]:
    prs = Presentation(str(path))
    slides_out: list[str] = []
    for idx, slide in enumerate(prs.slides, start=1):
        blocks: list[str] = []
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                text = shape.text_frame.text.strip()
                if text:
                    blocks.append(text)
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                    if cells:
                        blocks.append(" | ".join(cells))
        if blocks:
            slides_out.append(f"Slide {idx}:\n" + "\n".join(blocks))
    return None, "\n\n".join(slides_out).strip(), []


def _parse_xlsx(path: Path) -> tuple[str | None, str, list[str]]:
    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    sheets_out: list[str] = []
    try:
        for sheet in wb.worksheets:
            rows_out: list[str] = []
            for row in sheet.iter_rows(values_only=True):
                cells = [str(cell).strip() for cell in row if cell is not None and str(cell).strip()]
                if cells:
                    rows_out.append(" | ".join(cells))
            if rows_out:
                sheets_out.append(f"Sheet: {sheet.title}\n" + "\n".join(rows_out))
    finally:
        wb.close()
    return None, "\n\n".join(sheets_out).strip(), []


def _parse_pdf(path: Path) -> tuple[str | None, str, list[str]]:
    reader = PdfReader(str(path))
    pages: list[str] = []
    for page in reader.pages:
        extracted = (page.extract_text() or "").strip()
        if extracted:
            pages.append(extracted)
    warnings: list[str] = []
    text = "\n\n".join(pages).strip()
    if not text:
        warnings.append(
            "No extractable text found in PDF (it may be a scanned image PDF requiring OCR)."
        )
    return None, text, warnings


def _parse_html(path: Path) -> tuple[str | None, str, list[str]]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    title, text = _html_string_to_text(raw)
    return title, text, []


def _parse_xml(path: Path) -> tuple[str | None, str, list[str]]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    soup = BeautifulSoup(raw, "html.parser")
    text = soup.get_text("\n", strip=True)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return None, text, []


def _parse_eml(path: Path) -> tuple[str | None, str, list[str]]:
    msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(path.read_bytes())
    subject = str(msg.get("Subject", "") or "").strip() or None
    headers = []
    for key in ("Subject", "From", "To", "Date"):
        val = str(msg.get(key, "") or "").strip()
        if val:
            headers.append(f"{key}: {val}")

    body_part = msg.get_body(preferencelist=("plain", "html"))
    body_text = ""
    if body_part is not None:
        content = body_part.get_content()
        if body_part.get_content_type() == "text/html":
            _, body_text = _html_string_to_text(str(content))
        else:
            body_text = str(content).strip()
    elif not msg.is_multipart():
        body_text = str(msg.get_content()).strip()

    parts = []
    if headers:
        parts.append("\n".join(headers))
    if body_text:
        parts.append(body_text)
    return subject, "\n\n".join(parts).strip(), []


def _parse_delimited(path: Path, delimiter: str) -> tuple[str | None, str, list[str]]:
    with path.open("r", encoding="utf-8", errors="replace", newline="") as handle:
        reader = csv.reader(handle, delimiter=delimiter)
        rows = [" | ".join(cell.strip() for cell in row) for row in reader if any(row)]
    return None, "\n".join(rows).strip(), []


def _parse_json(path: Path) -> tuple[str | None, str, list[str]]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    parsed = json.loads(raw)
    return None, json.dumps(parsed, indent=2, ensure_ascii=False), []


def _parse_yaml(path: Path) -> tuple[str | None, str, list[str]]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    parsed = yaml.safe_load(raw)
    if parsed is None:
        return None, "", []
    if isinstance(parsed, (dict, list)):
        return None, yaml.safe_dump(parsed, sort_keys=False, allow_unicode=True).strip(), []
    return None, str(parsed).strip(), []


def _parse_toml(path: Path) -> tuple[str | None, str, list[str]]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    parsed = tomllib.loads(raw)
    return None, json.dumps(parsed, indent=2, ensure_ascii=False), []


_TEXT_EXTRACTORS: dict[str, tuple[str, Callable[[Path], tuple[str | None, str, list[str]]]]] = {
    ".txt": ("text", _parse_plain_text),
    ".rst": ("rst", _parse_plain_text),
    ".org": ("org", _parse_plain_text),
    ".log": ("log", _parse_plain_text),
    ".docx": ("docx", _parse_docx),
    ".odt": ("odt", _parse_odt),
    ".rtf": ("rtf", _parse_rtf),
    ".epub": ("epub", _parse_epub),
    ".pptx": ("pptx", _parse_pptx),
    ".xlsx": ("xlsx", _parse_xlsx),
    ".pdf": ("pdf", _parse_pdf),
    ".html": ("html", _parse_html),
    ".htm": ("html", _parse_html),
    ".xml": ("xml", _parse_xml),
    ".eml": ("eml", _parse_eml),
    ".csv": ("csv", lambda p: _parse_delimited(p, ",")),
    ".tsv": ("tsv", lambda p: _parse_delimited(p, "\t")),
    ".json": ("json", _parse_json),
    ".yaml": ("yaml", _parse_yaml),
    ".yml": ("yaml", _parse_yaml),
    ".toml": ("toml", _parse_toml),
}


def parse_file_for_keep(
    path: Path,
    markdown_mode: str = "clean_text",
    as_checklist: bool = False,
    title_override: str | None = None,
    extra_labels: list[str] | None = None,
    max_chars: int = 18500,
) -> ParsedDocument:
    """Parse any supported local file into a normalized ParsedDocument ready for Google Keep."""
    ext = path.suffix.lower()
    merged_extra_labels = _dedupe_labels(extra_labels or [])

    if ext in BINARY_GUIDANCE_EXTENSIONS or ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Unsupported file type '{ext or '(none)'}' for Google Keep import. "
            "Google Keep APIs do not support uploading binary files or image attachments directly. "
            "Upload binary files/images to Google Drive instead and paste the Drive link into a Keep note."
        )

    if ext in MARKDOWN_EXTENSIONS:
        return _parse_markdown(
            path=path,
            markdown_mode=markdown_mode,
            as_checklist=as_checklist,
            title_override=title_override,
            extra_labels=merged_extra_labels,
            max_chars=max_chars,
        )

    file_type, extractor = _TEXT_EXTRACTORS[ext]
    inferred_title, body_text, warnings = extractor(path)

    title = (
        (title_override.strip() if title_override else "")
        or (inferred_title.strip() if inferred_title else "")
        or path.stem
    )

    checklist_items: list[tuple[str, bool]] | None = None
    if as_checklist and body_text:
        lines = [line.strip() for line in body_text.splitlines() if line.strip()]
        checklist_items = [(line, False) for line in lines] or None

    chunks = chunk_text(body_text, max_chars=max_chars)
    return ParsedDocument(
        source_path=str(path),
        file_type=file_type,
        title=title,
        chunks=chunks,
        checklist_items=checklist_items,
        labels=merged_extra_labels,
        total_chars=len(body_text),
        markdown_mode=markdown_mode,
        warnings=warnings,
    )
