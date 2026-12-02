"""Theme-neutral HTML formatting and validation for Blogger draft posts."""

from __future__ import annotations

import html as html_lib
import re
from typing import Any

import markdown as md
from bs4 import BeautifulSoup, NavigableString

SUPPORTED_INPUT_FORMATS = {"markdown", "plain_text", "html"}
SUPPORTED_STYLE_PRESETS = {"clean_semantic", "styled_responsive"}

FONT_STACK = (
    '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif'
)
BODY_STYLE = (
    f"font-family: {FONT_STACK}; "
    "font-size: clamp(16px, 0.95rem + 0.35vw, 18.5px); "
    "line-height: 1.75; "
    "color: #1f2937;"
)
HEADING_STYLE = (
    f"font-family: {FONT_STACK}; "
    "font-size: clamp(19px, 1.05rem + 0.45vw, 22px); "
    "line-height: 1.38; "
    "font-weight: 700; "
    "color: #0f172a;"
)
DIVIDER_STYLE = "border: 0; width: 100%; height: 1px; background-color: #cbd5e1; margin: 24px 0;"
IMAGE_STYLE = "max-width: 100%; height: auto; display: block; margin: 16px auto;"

_HR_LINE_RE = re.compile(r"^\s*([-*_])\1{2,}\s*$")


def _plain_text_to_html(text: str) -> str:
    blocks = re.split(r"\n\s*\n", text.strip())
    parts: list[str] = []
    for block in blocks:
        stripped = block.strip()
        if not stripped:
            continue
        if _HR_LINE_RE.match(stripped):
            parts.append("<hr />")
            continue
        lines = [line.rstrip() for line in stripped.splitlines()]
        escaped_lines = "<br />".join(html_lib.escape(line) for line in lines)
        parts.append(f"<p>{escaped_lines}</p>")
    return "\n".join(parts)


def _merge_style(existing: str | None, addition: str) -> str:
    if not existing or not str(existing).strip():
        return addition
    clean_existing = str(existing).strip().rstrip(";")
    return f"{addition} {clean_existing};"


def _strip_script_tags(soup: BeautifulSoup) -> int:
    scripts = soup.find_all("script")
    count = len(scripts)
    for tag in scripts:
        tag.decompose()
    return count


def validate_draft_html(html_content: str) -> dict[str, Any]:
    """Validate draft HTML for Blogger API v3 compatibility (allows *.blogspot.com and custom domains)."""
    errors: list[str] = []
    warnings: list[str] = []

    soup = BeautifulSoup(html_content, "html.parser")

    scripts = soup.find_all("script")
    if scripts:
        warnings.append(
            f"Found {len(scripts)} <script> tag(s); scripts are discouraged in Blogger post bodies."
        )

    images = soup.find_all("img")
    for img in images:
        src = str(img.get("src", "")).strip()
        if not src:
            errors.append("Found an <img> tag with an empty src attribute.")
        elif not src.lower().startswith(("https://", "http://")):
            errors.append(
                f"Image src '{src}' is not a hosted http(s):// URL. "
                "Blogger API v3 does not accept local file paths or raw binary uploads; "
                "host images externally and reference their https:// URL."
            )

        alt = str(img.get("alt", "")).strip()
        if not alt:
            warnings.append(f"Image '{src or '(no src)'}' is missing descriptive alt text.")

    paragraphs = soup.find_all("p")
    headings = soup.find_all(["h1", "h2", "h3", "h4"])
    word_count = len(soup.get_text(" ", strip=True).split())

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "stats": {
            "paragraph_count": len(paragraphs),
            "heading_count": len(headings),
            "image_count": len(images),
            "word_count": word_count,
        },
    }


def format_draft_html(
    content: str,
    input_format: str = "markdown",
    style_preset: str = "clean_semantic",
) -> dict[str, Any]:
    """Convert markdown, plain_text, or html into Blogger-ready draft HTML."""
    fmt = input_format.strip().lower()
    if fmt not in SUPPORTED_INPUT_FORMATS:
        raise ValueError(
            f"Unsupported input_format '{input_format}'. Use 'markdown', 'plain_text', or 'html'."
        )

    preset = style_preset.strip().lower()
    if preset not in SUPPORTED_STYLE_PRESETS:
        raise ValueError(
            f"Unsupported style_preset '{style_preset}'. Use 'clean_semantic' or 'styled_responsive'."
        )

    if fmt == "markdown":
        raw_html = md.markdown(content, extensions=["extra", "sane_lists"])
    elif fmt == "plain_text":
        raw_html = _plain_text_to_html(content)
    else:
        raw_html = content

    soup = BeautifulSoup(raw_html, "html.parser")
    stripped_scripts = _strip_script_tags(soup)

    if preset == "styled_responsive":
        wrapper = soup.new_tag("div")
        wrapper["style"] = f"font-family: {FONT_STACK}; color: #1f2937;"
        for node in list(soup.contents):
            if isinstance(node, NavigableString) and not str(node).strip():
                node.extract()
                continue
            wrapper.append(node)
        soup.append(wrapper)

        for tag in wrapper.find_all(["p", "li", "blockquote"]):
            tag["style"] = _merge_style(tag.get("style"), BODY_STYLE)
        for tag in wrapper.find_all(["h2", "h3"]):
            tag["style"] = _merge_style(tag.get("style"), HEADING_STYLE)
        for tag in wrapper.find_all("hr"):
            tag["style"] = _merge_style(tag.get("style"), DIVIDER_STYLE)
        for img in wrapper.find_all("img"):
            if not img.get("style"):
                img["style"] = IMAGE_STYLE

    formatted_html = str(soup).strip()
    validation = validate_draft_html(formatted_html)
    if stripped_scripts > 0:
        validation["warnings"].append(
            f"Stripped {stripped_scripts} <script> tag(s) for Blogger draft hygiene."
        )

    return {
        "html": formatted_html,
        "style_preset": preset,
        "input_format": fmt,
        "validation": validation,
    }
