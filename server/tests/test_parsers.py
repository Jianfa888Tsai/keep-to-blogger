"""Unit tests for keep_to_blogger_mcp.parsers across all supported formats."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import openpyxl
import pytest
from docx import Document
from pptx import Presentation

from keep_to_blogger_mcp.parsers import chunk_text, parse_file_for_keep


def _build_minimal_pdf(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        (
            f"5 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"\nendstream\nendobj\n"
        ),
    ]
    body = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(body))
        body.extend(obj)
    xref_start = len(body)
    body.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets[1:]:
        body.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    body.extend(
        (
            f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
            f"startxref\n{xref_start}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(body)


def test_parse_markdown_clean_and_raw_modes(tmp_path: Path) -> None:
    md_file = tmp_path / "draft.md"
    md_file.write_text(
        "---\n"
        "title: Frontmatter Title\n"
        "tags: [Productivity, Writing]\n"
        "---\n\n"
        "# Heading Title\n\n"
        "See [Example Blog](https://myblog.blogspot.com/) for **clean** notes.\n",
        encoding="utf-8",
    )

    clean_doc = parse_file_for_keep(
        md_file,
        markdown_mode="clean_text",
        extra_labels=["Writing", "blog-ready"],
    )
    assert clean_doc.title == "Frontmatter Title"
    assert clean_doc.labels == ["Productivity", "Writing", "blog-ready"]
    assert clean_doc.checklist_items is None
    assert "Example Blog (https://myblog.blogspot.com/)" in clean_doc.chunks[0]
    assert "**" not in clean_doc.chunks[0]

    raw_doc = parse_file_for_keep(md_file, markdown_mode="raw_markdown")
    assert "**clean**" in raw_doc.chunks[0]
    assert "[Example Blog](https://myblog.blogspot.com/)" in raw_doc.chunks[0]


def test_parse_markdown_checklist_detection(tmp_path: Path) -> None:
    checklist_file = tmp_path / "tasks.md"
    checklist_file.write_text(
        "# Weekend Tasks\n\n"
        "- [ ] Draft blog post\n"
        "- [x] Review labels\n",
        encoding="utf-8",
    )
    doc = parse_file_for_keep(checklist_file, markdown_mode="clean_text")
    assert doc.title == "Weekend Tasks"
    assert doc.checklist_items == [
        ("Draft blog post", False),
        ("Review labels", True),
    ]


def test_chunk_text_splits_long_txt_on_paragraph_boundaries(tmp_path: Path) -> None:
    para = ("A" * 8000) + "\n\n" + ("B" * 8000) + "\n\n" + ("C" * 8000)
    txt_file = tmp_path / "long.txt"
    txt_file.write_text(para, encoding="utf-8")

    doc = parse_file_for_keep(txt_file, max_chars=18500)
    assert len(doc.chunks) == 2
    assert all(len(c) <= 18500 for c in doc.chunks)
    assert "AAAA" in doc.chunks[0]
    assert "BBBB" in doc.chunks[0]
    assert "CCCC" in doc.chunks[1]

    direct_chunks = chunk_text("word " * 500, max_chars=200)
    assert len(direct_chunks) > 1
    assert all(len(c) <= 200 for c in direct_chunks)


def test_parse_office_ebook_pdf_web_email_and_data_formats(tmp_path: Path) -> None:
    # DOCX
    docx_file = tmp_path / "notes.docx"
    document = Document()
    document.add_heading("Project Notes", level=1)
    document.add_paragraph("Clean summary text.")
    document.save(str(docx_file))
    docx_doc = parse_file_for_keep(docx_file)
    assert docx_doc.file_type == "docx"
    assert "Clean summary text." in docx_doc.chunks[0]

    # ODT
    odt_file = tmp_path / "notes.odt"
    with zipfile.ZipFile(odt_file, "w") as zf:
        zf.writestr(
            "content.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
            "<office:body><office:text>"
            "<text:h>ODT Heading</text:h>"
            "<text:p>ODT body paragraph.</text:p>"
            "</office:text></office:body></office:document-content>",
        )
    odt_doc = parse_file_for_keep(odt_file)
    assert odt_doc.file_type == "odt"
    assert "ODT Heading" in odt_doc.chunks[0]
    assert "ODT body paragraph." in odt_doc.chunks[0]

    # RTF
    rtf_file = tmp_path / "memo.rtf"
    rtf_file.write_text(
        r"{\rtf1\ansi\deff0 {\fonttbl {\f0 Arial;}} Hello RTF \par Second line.}",
        encoding="utf-8",
    )
    rtf_doc = parse_file_for_keep(rtf_file)
    assert rtf_doc.file_type == "rtf"
    assert "Hello RTF" in rtf_doc.chunks[0]

    # EPUB
    epub_file = tmp_path / "book.epub"
    with zipfile.ZipFile(epub_file, "w") as zf:
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?>'
            '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            "<rootfiles>"
            '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
            "</rootfiles></container>",
        )
        zf.writestr(
            "OEBPS/content.opf",
            '<?xml version="1.0"?>'
            '<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            "<metadata><dc:title>Sample Book</dc:title></metadata>"
            "<manifest>"
            '<item id="ch1" href="chap1.xhtml" media-type="application/xhtml+xml"/>'
            "</manifest>"
            '<spine><itemref idref="ch1"/></spine></package>',
        )
        zf.writestr(
            "OEBPS/chap1.xhtml",
            "<html><body><h1>Chapter 1</h1><p>EPUB chapter text.</p></body></html>",
        )
    epub_doc = parse_file_for_keep(epub_file)
    assert epub_doc.file_type == "epub"
    assert epub_doc.title == "Sample Book"
    assert "EPUB chapter text." in epub_doc.chunks[0]

    # PPTX
    pptx_file = tmp_path / "deck.pptx"
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Slide Deck Title"
    slide.placeholders[1].text = "Key bullet point"
    prs.save(str(pptx_file))
    pptx_doc = parse_file_for_keep(pptx_file)
    assert pptx_doc.file_type == "pptx"
    assert "Slide 1:" in pptx_doc.chunks[0]
    assert "Key bullet point" in pptx_doc.chunks[0]

    # XLSX
    xlsx_file = tmp_path / "sheet.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Ideas"
    ws.append(["Topic", "Status"])
    ws.append(["Keep Plugin", "Ready"])
    wb.save(str(xlsx_file))
    xlsx_doc = parse_file_for_keep(xlsx_file)
    assert xlsx_doc.file_type == "xlsx"
    assert "Sheet: Ideas" in xlsx_doc.chunks[0]
    assert "Keep Plugin | Ready" in xlsx_doc.chunks[0]

    # PDF
    pdf_file = tmp_path / "sample.pdf"
    pdf_file.write_bytes(_build_minimal_pdf("Hello Keep from PDF"))
    pdf_doc = parse_file_for_keep(pdf_file)
    assert pdf_doc.file_type == "pdf"
    assert "Hello Keep from PDF" in pdf_doc.chunks[0]

    # HTML
    html_file = tmp_path / "page.html"
    html_file.write_text(
        "<html><head><title>Web Clip</title><script>bad()</script></head>"
        "<body><p>Useful paragraph.</p></body></html>",
        encoding="utf-8",
    )
    html_doc = parse_file_for_keep(html_file)
    assert html_doc.title == "Web Clip"
    assert "Useful paragraph." in html_doc.chunks[0]
    assert "bad()" not in html_doc.chunks[0]

    # EML
    eml_file = tmp_path / "message.eml"
    eml_file.write_text(
        "Subject: Newsletter Idea\n"
        "From: writer@example.com\n"
        "To: editor@example.com\n"
        "Content-Type: text/plain; charset=utf-8\n\n"
        "Email body note content.\n",
        encoding="utf-8",
    )
    eml_doc = parse_file_for_keep(eml_file)
    assert eml_doc.file_type == "eml"
    assert eml_doc.title == "Newsletter Idea"
    assert "Email body note content." in eml_doc.chunks[0]

    # CSV, TSV, JSON, YAML, TOML
    csv_file = tmp_path / "table.csv"
    csv_file.write_text("Tool,Cost\nBlogger,Free\n", encoding="utf-8")
    assert "Tool | Cost" in parse_file_for_keep(csv_file).chunks[0]

    tsv_file = tmp_path / "table.tsv"
    tsv_file.write_text("Key\tVal\nAlpha\tBeta\n", encoding="utf-8")
    assert "Alpha | Beta" in parse_file_for_keep(tsv_file).chunks[0]

    json_file = tmp_path / "data.json"
    json_file.write_text(json.dumps({"blog": "https://example.blogspot.com/"}), encoding="utf-8")
    assert '"blog": "https://example.blogspot.com/"' in parse_file_for_keep(json_file).chunks[0]

    yaml_file = tmp_path / "meta.yaml"
    yaml_file.write_text("topic: notes\ntags:\n  - keep\n  - blogger\n", encoding="utf-8")
    yaml_doc = parse_file_for_keep(yaml_file)
    assert yaml_doc.file_type == "yaml"
    assert "topic: notes" in yaml_doc.chunks[0]

    toml_file = tmp_path / "settings.toml"
    toml_file.write_text('[site]\nname = "Demo"\n', encoding="utf-8")
    toml_doc = parse_file_for_keep(toml_file)
    assert toml_doc.file_type == "toml"
    assert '"name": "Demo"' in toml_doc.chunks[0]


def test_binary_file_rejected_with_drive_guidance(tmp_path: Path) -> None:
    img_file = tmp_path / "photo.png"
    img_file.write_bytes(b"\x89PNG\r\n\x1a\n")

    with pytest.raises(ValueError, match="Google Drive"):
        parse_file_for_keep(img_file)
