"""Unified stdio MCP server for Keep to Blogger Drafts."""

from __future__ import annotations

import logging
import os
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from keep_to_blogger_mcp import __version__
from keep_to_blogger_mcp.blogger_client import BloggerClient
from keep_to_blogger_mcp.config import VALID_KEEP_BACKENDS, load_config
from keep_to_blogger_mcp.formatter import format_draft_html
from keep_to_blogger_mcp.keep_backend import KeepBackend, create_keep_backend
from keep_to_blogger_mcp.parsers import SUPPORTED_EXTENSIONS, parse_file_for_keep
from keep_to_blogger_mcp.security import validate_allowed_dir, validate_allowed_path

# CRITICAL: stdio MCP servers must log strictly to stderr, never stdout.
logging.basicConfig(
    stream=sys.stderr,
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("keep-to-blogger-mcp")

mcp = MCPServer("keep-to-blogger-mcp")

_config = load_config()
_blogger = BloggerClient(_config)
_keep_backend_cached: KeepBackend | None = None


def _get_keep_backend() -> KeepBackend:
    global _keep_backend_cached
    if _keep_backend_cached is None:
        _keep_backend_cached = create_keep_backend(_config)
    return _keep_backend_cached


def _prepare_validated_draft_html(
    content: str,
    input_format: str,
    style_preset: str,
) -> dict[str, Any]:
    return format_draft_html(
        content=content,
        input_format=input_format,
        style_preset=style_preset,
    )


def _normalize_extension_filter(extensions: list[str] | None) -> tuple[set[str], list[str]]:
    if not extensions:
        return set(SUPPORTED_EXTENSIONS), []
    requested = {
        (ext.strip().lower() if ext.strip().startswith(".") else f".{ext.strip().lower()}")
        for ext in extensions
        if ext and ext.strip()
    }
    unsupported = sorted(requested - SUPPORTED_EXTENSIONS)
    allowed = requested & SUPPORTED_EXTENSIONS
    return allowed, unsupported


@mcp.tool()
def doctor_check() -> dict[str, Any]:
    """Inspect setup readiness, paths, Keep backend status, and Blogger OAuth status without exposing secrets."""
    backend_key = _config.keep_backend.strip().lower()
    if backend_key not in VALID_KEEP_BACKENDS:
        keep_status: dict[str, Any] = {
            "backend": _config.keep_backend,
            "ready": False,
            "error": (
                f"Invalid KEEP_BACKEND '{_config.keep_backend}'. "
                f"Expected one of: {', '.join(sorted(VALID_KEEP_BACKENDS))}."
            ),
        }
    else:
        keep_status = _get_keep_backend().status()

    blogger_status = _blogger.status()
    plugin_root = os.getenv("PLUGIN_ROOT", "").strip()
    return {
        "server": "keep-to-blogger-mcp",
        "version": __version__,
        "plugin_root": plugin_root,
        "data_dir": str(_config.data_dir),
        "allowed_dirs": [str(p) for p in _config.keep_allowed_dirs],
        "max_note_chars": _config.keep_max_note_chars,
        "keep": keep_status,
        "blogger": blogger_status,
    }


@mcp.tool()
def preview_file_import(
    file_path: str,
    markdown_mode: str = "clean_text",
    as_checklist: bool = False,
    title_override: str | None = None,
    labels: list[str] | None = None,
) -> dict[str, Any]:
    """Validate path allowlist and parse a local file offline without touching Google Keep."""
    safe_path = validate_allowed_path(file_path, _config.keep_allowed_dirs)
    doc = parse_file_for_keep(
        path=safe_path,
        markdown_mode=markdown_mode,
        as_checklist=as_checklist,
        title_override=title_override,
        extra_labels=labels,
        max_chars=_config.keep_max_note_chars,
    )
    payload = asdict(doc)
    payload["chunk_count"] = len(doc.chunks)
    return payload


@mcp.tool()
def import_file_to_keep(
    file_path: str,
    markdown_mode: str = "clean_text",
    as_checklist: bool = False,
    title_override: str | None = None,
    labels: list[str] | None = None,
    pinned: bool = False,
) -> dict[str, Any]:
    """Parse an allowed local file and import it into Google Keep (supports Markdown, text, DOCX, ODT, RTF, EPUB, PPTX, XLSX, PDF, HTML, EML, CSV/TSV, JSON/YAML/TOML)."""
    safe_path = validate_allowed_path(file_path, _config.keep_allowed_dirs)
    doc = parse_file_for_keep(
        path=safe_path,
        markdown_mode=markdown_mode,
        as_checklist=as_checklist,
        title_override=title_override,
        extra_labels=labels,
        max_chars=_config.keep_max_note_chars,
    )
    return _get_keep_backend().import_parsed_document(doc, pinned=pinned)


@mcp.tool()
def import_folder_to_keep(
    dir_path: str,
    recursive: bool = False,
    extensions: list[str] | None = None,
    markdown_mode: str = "clean_text",
    labels: list[str] | None = None,
    pinned: bool = False,
    max_files: int = 50,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Preview (dry_run=True by default) or batch-import supported files from an allowlisted folder into Google Keep."""
    safe_dir = validate_allowed_dir(dir_path, _config.keep_allowed_dirs)
    allowed_exts, unsupported_exts = _normalize_extension_filter(extensions)
    clamped_max = max(1, min(int(max_files), 200))

    iterator = safe_dir.rglob("*") if recursive else safe_dir.iterdir()
    candidates: list[Path] = []
    skipped_unsupported: list[str] = []
    skipped_unsafe: list[str] = []

    for entry in sorted(iterator, key=lambda p: str(p)):
        if entry.name.startswith("."):
            continue
        if any(part.startswith(".") for part in entry.relative_to(safe_dir).parts):
            continue
        if entry.is_dir():
            continue
        ext = entry.suffix.lower()
        if ext not in allowed_exts:
            skipped_unsupported.append(str(entry))
            continue
        try:
            verified = validate_allowed_path(str(entry), _config.keep_allowed_dirs)
        except (PermissionError, FileNotFoundError, ValueError):
            skipped_unsafe.append(str(entry))
            continue
        candidates.append(verified)
        if len(candidates) >= clamped_max:
            break

    previews: list[dict[str, Any]] = []
    parsed_docs = []
    parse_errors: list[dict[str, str]] = []

    for file_path in candidates:
        try:
            doc = parse_file_for_keep(
                path=file_path,
                markdown_mode=markdown_mode,
                as_checklist=False,
                title_override=None,
                extra_labels=labels,
                max_chars=_config.keep_max_note_chars,
            )
            parsed_docs.append(doc)
            previews.append(
                {
                    "source_path": doc.source_path,
                    "file_type": doc.file_type,
                    "title": doc.title,
                    "chunk_count": len(doc.chunks),
                    "total_chars": doc.total_chars,
                    "labels": doc.labels,
                    "is_checklist": bool(doc.checklist_items),
                    "warnings": doc.warnings,
                }
            )
        except Exception as exc:
            parse_errors.append({"file": str(file_path), "error": str(exc)})

    base_summary: dict[str, Any] = {
        "directory": str(safe_dir),
        "recursive": recursive,
        "dry_run": dry_run,
        "matched_count": len(parsed_docs),
        "total_planned_notes": sum(len(doc.chunks) for doc in parsed_docs),
        "skipped_unsupported_count": len(skipped_unsupported),
        "skipped_unsupported": skipped_unsupported[:25],
        "skipped_unsafe_count": len(skipped_unsafe),
        "unsupported_extension_filters": unsupported_exts,
        "parse_errors": parse_errors,
    }

    if dry_run:
        base_summary["previews"] = previews
        return base_summary

    backend = _get_keep_backend()
    imported: list[dict[str, Any]] = []
    import_errors: list[dict[str, str]] = []
    for doc in parsed_docs:
        try:
            imported.append(backend.import_parsed_document(doc, pinned=pinned))
        except Exception as exc:
            import_errors.append({"file": doc.source_path, "error": str(exc)})

    base_summary["imported_count"] = len(imported)
    base_summary["imported"] = imported
    base_summary["import_errors"] = import_errors
    return base_summary


@mcp.tool()
def create_keep_note(
    title: str,
    text: str,
    labels: list[str] | None = None,
    pinned: bool = False,
) -> dict[str, Any]:
    """Create a Google Keep note directly from text (auto-splits if exceeding max_note_chars)."""
    return _get_keep_backend().create_note(
        title=title,
        text=text,
        labels=labels,
        pinned=pinned,
    )


@mcp.tool()
def list_keep_notes(
    label: str | None = None,
    query: str | None = None,
    include_archived: bool = False,
    limit: int = 25,
) -> dict[str, Any]:
    """List or search notes in Google Keep by optional label or text query."""
    return _get_keep_backend().list_notes(
        label=label,
        query=query,
        include_archived=include_archived,
        limit=limit,
    )


@mcp.tool()
def get_keep_note(note_id: str) -> dict[str, Any]:
    """Fetch the full title, text or checklist items, labels, and attachment count of a Google Keep note."""
    return _get_keep_backend().get_note(note_id=note_id)


@mcp.tool()
def tag_keep_note_drafted(
    note_id: str,
    blog_name: str,
    dashboard_url: str,
    post_id: str,
    draft_label: str = "blogger-draft",
) -> dict[str, Any]:
    """Optionally tag a Keep note with a draft label and Blogger dashboard reference to avoid duplicate drafting."""
    return _get_keep_backend().tag_note_drafted(
        note_id=note_id,
        blog_name=blog_name,
        dashboard_url=dashboard_url,
        post_id=post_id,
        draft_label=draft_label,
    )


@mcp.tool()
def list_user_blogs() -> dict[str, Any]:
    """List all Blogger blogs owned or authored by the authenticated Google account."""
    blogs = _blogger.list_user_blogs()
    return {
        "count": len(blogs),
        "blogs": blogs,
    }


@mcp.tool()
def resolve_blog_by_url(blog_url: str) -> dict[str, Any]:
    """Resolve any Blogger.com (*.blogspot.com) or custom-domain Blogger URL into its blog_id, name, and dashboard URL."""
    return _blogger.resolve_blog_by_url(blog_url=blog_url)


@mcp.tool()
def get_blog_context(
    blog_id: str | None = None,
    blog_url: str | None = None,
    max_results: int = 100,
) -> dict[str, Any]:
    """Fetch existing published post titles and label counts from the target Blogger blog (works on both public and private blogs)."""
    return _blogger.get_blog_context(
        blog_id=blog_id,
        blog_url=blog_url,
        max_results=max_results,
    )


@mcp.tool()
def preview_blogger_draft_html(
    content: str,
    input_format: str = "markdown",
    style_preset: str = "clean_semantic",
) -> dict[str, Any]:
    """Convert Markdown, plain_text, or HTML into theme-neutral Blogger draft HTML and validate before creating a draft."""
    return _prepare_validated_draft_html(
        content=content,
        input_format=input_format,
        style_preset=style_preset,
    )


@mcp.tool()
def create_blogger_draft(
    title: str,
    content: str,
    labels: list[str] | None = None,
    input_format: str = "markdown",
    style_preset: str = "clean_semantic",
    blog_id: str | None = None,
    blog_url: str | None = None,
) -> dict[str, Any]:
    """Create a private, unpublished Blogger DRAFT post (strictly enforces isDraft=True) on the user's chosen blog."""
    formatted = _prepare_validated_draft_html(
        content=content,
        input_format=input_format,
        style_preset=style_preset,
    )
    validation = formatted["validation"]
    if not validation["valid"]:
        return {
            "created": False,
            "blocked_by_validation": True,
            "errors": validation["errors"],
            "warnings": validation["warnings"],
        }

    created = _blogger.create_draft(
        title=title,
        html_content=formatted["html"],
        labels=labels,
        blog_id=blog_id,
        blog_url=blog_url,
    )
    created["created"] = True
    created["warnings"] = validation["warnings"]
    return created


@mcp.tool()
def list_blogger_drafts(
    blog_id: str | None = None,
    blog_url: str | None = None,
    max_results: int = 20,
    fetch_bodies: bool = False,
) -> dict[str, Any]:
    """List unpublished DRAFT posts on the user's target Blogger blog."""
    return _blogger.list_drafts(
        blog_id=blog_id,
        blog_url=blog_url,
        max_results=max_results,
        fetch_bodies=fetch_bodies,
    )


@mcp.tool()
def update_blogger_draft(
    post_id: str,
    title: str | None = None,
    content: str | None = None,
    labels: list[str] | None = None,
    input_format: str = "markdown",
    style_preset: str = "clean_semantic",
    blog_id: str | None = None,
    blog_url: str | None = None,
) -> dict[str, Any]:
    """Update an existing Blogger DRAFT post (refuses to modify LIVE or SCHEDULED posts)."""
    html_body: str | None = None
    warnings: list[str] = []

    if content is not None:
        formatted = _prepare_validated_draft_html(
            content=content,
            input_format=input_format,
            style_preset=style_preset,
        )
        validation = formatted["validation"]
        if not validation["valid"]:
            return {
                "updated": False,
                "blocked_by_validation": True,
                "errors": validation["errors"],
                "warnings": validation["warnings"],
            }
        html_body = formatted["html"]
        warnings = validation["warnings"]

    updated = _blogger.update_draft(
        post_id=post_id,
        title=title,
        html_content=html_body,
        labels=labels,
        blog_id=blog_id,
        blog_url=blog_url,
    )
    updated["updated"] = True
    if warnings:
        updated["warnings"] = warnings
    return updated


@mcp.resource("keep-to-blogger://guidelines")
def get_plugin_guidelines() -> str:
    """General workflow guidelines for Keep to Blogger Drafts."""
    return (
        "Keep to Blogger Drafts Guidelines:\n"
        "1. Never ask users for OAuth secrets, cookies, or Master Tokens in chat — direct them to keep-to-blogger-cli.\n"
        "2. Preview local files (preview_file_import) and dry-run folders (import_folder_to_keep) before importing into Keep.\n"
        "3. Call list_user_blogs or resolve_blog_by_url to identify and confirm the user's target Blogger blog.\n"
        "4. Call get_blog_context before drafting so titles avoid duplicates and labels match the user's blog taxonomy.\n"
        "5. Drafts only: create_blogger_draft always enforces isDraft=True and update_blogger_draft only edits DRAFT posts.\n"
        "6. Return the user's Blogger dashboard URL (https://www.blogger.com/blog/posts/<blog_id>) for manual publishing."
    )


def main() -> None:
    """Entry point for running keep-to-blogger-mcp over stdio."""
    logger.info(
        "Starting keep-to-blogger-mcp v%s (keep_backend=%s, allowed_dirs=%s)",
        __version__,
        _config.keep_backend,
        [str(d) for d in _config.keep_allowed_dirs],
    )
    mcp.run()


if __name__ == "__main__":
    main()
