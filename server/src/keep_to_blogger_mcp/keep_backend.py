"""Pluggable Google Keep backends: gkeepapi (personal), takeout_local (read-only), and workspace_api."""

from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Callable

import gkeepapi
import google.oauth2.service_account
import keyring
from bs4 import BeautifulSoup
from googleapiclient.discovery import build

from keep_to_blogger_mcp.config import VALID_KEEP_BACKENDS, PluginConfig
from keep_to_blogger_mcp.parsers import ParsedDocument, chunk_text, format_chunk_title

logger = logging.getLogger(__name__)

WORKSPACE_KEEP_SCOPES = ["https://www.googleapis.com/auth/keep"]


class KeepAuthError(RuntimeError):
    """Raised when Google Keep backend configuration or credentials are missing or invalid."""


class KeepBackendReadOnlyError(RuntimeError):
    """Raised when attempting a write operation on a read-only Keep backend (such as takeout_local)."""


def _make_snippet(text: str, max_len: int = 180) -> str:
    compact = " ".join(text.split())
    if len(compact) <= max_len:
        return compact
    return compact[:max_len] + "..."


def _filter_and_slice_notes(
    notes: list[dict[str, Any]],
    label: str | None = None,
    query: str | None = None,
    include_archived: bool = False,
    limit: int = 25,
) -> dict[str, Any]:
    """Filter serialized note records uniformly across backends."""
    clean_label = label.strip().lower() if label else None
    clean_query = query.strip().lower() if query else None
    clamped_limit = max(1, min(int(limit), 200))

    matched: list[dict[str, Any]] = []
    for item in notes:
        if item.get("trashed"):
            continue
        if not include_archived and item.get("archived"):
            continue

        note_labels = item.get("labels") or []
        if clean_label and not any(lbl.lower() == clean_label for lbl in note_labels):
            continue

        body_text = str(item.get("_search_text", ""))
        if clean_query:
            haystack = f"{item.get('title', '')}\n{body_text}".lower()
            if clean_query not in haystack:
                continue

        summary = {
            "note_id": item["note_id"],
            "title": item["title"],
            "type": item["type"],
            "labels": note_labels,
            "pinned": bool(item.get("pinned", False)),
            "archived": bool(item.get("archived", False)),
            "attachment_count": int(item.get("attachment_count", 0)),
            "snippet": _make_snippet(body_text),
        }
        matched.append(summary)
        if len(matched) >= clamped_limit:
            break

    return {
        "count": len(matched),
        "notes": matched,
    }


class KeepBackend(ABC):
    """Abstract interface implemented by every Google Keep backend."""

    backend_name: str
    is_writable: bool

    @abstractmethod
    def status(self) -> dict[str, Any]:
        """Return non-secret readiness and configuration details."""

    @abstractmethod
    def list_notes(
        self,
        label: str | None = None,
        query: str | None = None,
        include_archived: bool = False,
        limit: int = 25,
    ) -> dict[str, Any]:
        """List or search Google Keep notes."""

    @abstractmethod
    def get_note(self, note_id: str) -> dict[str, Any]:
        """Fetch full details of a single Google Keep note."""

    @abstractmethod
    def create_note(
        self,
        title: str,
        text: str,
        labels: list[str] | None = None,
        pinned: bool = False,
    ) -> dict[str, Any]:
        """Create one or more text notes in Google Keep."""

    @abstractmethod
    def create_checklist(
        self,
        title: str,
        items: list[tuple[str, bool]],
        labels: list[str] | None = None,
        pinned: bool = False,
    ) -> dict[str, Any]:
        """Create a checklist note in Google Keep."""

    @abstractmethod
    def import_parsed_document(
        self,
        doc: ParsedDocument,
        pinned: bool = False,
    ) -> dict[str, Any]:
        """Persist a ParsedDocument into Google Keep."""

    @abstractmethod
    def tag_note_drafted(
        self,
        note_id: str,
        blog_name: str,
        dashboard_url: str,
        post_id: str,
        draft_label: str = "blogger-draft",
    ) -> dict[str, Any]:
        """Tag a Keep note after creating a Blogger draft to avoid duplicate drafting."""


# ---------------------------------------------------------------------------
# Backend 1: gkeepapi (Personal @gmail.com Read/Write via OS credential store)
# ---------------------------------------------------------------------------


def _gkeep_labels(note: Any) -> list[str]:
    try:
        return sorted(
            [str(label.name) for label in note.labels.all()],
            key=lambda s: s.lower(),
        )
    except Exception:
        return []


def _gkeep_text(note: Any) -> str:
    if hasattr(note, "items") and not isinstance(getattr(note, "items"), str):
        items = list(getattr(note, "items", []) or [])
        if items and not getattr(note, "text", None):
            lines = []
            for item in items:
                marker = "[x]" if getattr(item, "checked", False) else "[ ]"
                lines.append(f"- {marker} {getattr(item, 'text', '')}")
            return "\n".join(lines)
    return str(getattr(note, "text", "") or "")


def _serialize_gkeep_note(note: Any, include_body: bool = False) -> dict[str, Any]:
    is_list = type(note).__name__ == "List" or (
        hasattr(note, "items") and isinstance(getattr(note, "items", None), list)
    )
    text = _gkeep_text(note)
    blobs = list(getattr(note, "blobs", []) or [])

    data: dict[str, Any] = {
        "note_id": str(getattr(note, "id", "")),
        "title": str(getattr(note, "title", "") or ""),
        "type": "list" if is_list else "note",
        "labels": _gkeep_labels(note),
        "pinned": bool(getattr(note, "pinned", False)),
        "archived": bool(getattr(note, "archived", False)),
        "trashed": bool(getattr(note, "trashed", False) or getattr(note, "deleted", False)),
        "attachment_count": len(blobs),
    }

    if include_body:
        data["text"] = text
        if is_list:
            data["items"] = [
                {
                    "text": str(getattr(item, "text", "")),
                    "checked": bool(getattr(item, "checked", False)),
                }
                for item in getattr(note, "items", [])
            ]
    else:
        data["_search_text"] = text
        data["snippet"] = _make_snippet(text)

    return data


class GKeepApiBackend(KeepBackend):
    """Unofficial personal Google Keep backend via gkeepapi + OS credential store."""

    backend_name = "gkeepapi"
    is_writable = True

    def __init__(
        self,
        config: PluginConfig,
        keep_instance: Any | None = None,
        token_getter: Callable[[str, str], str | None] | None = None,
    ) -> None:
        self.config = config
        self._keep = keep_instance
        self._token_getter = token_getter or keyring.get_password
        self._authenticated = False

    def status(self) -> dict[str, Any]:
        email = self.config.keep_email
        has_token = False
        if email:
            try:
                has_token = bool(
                    self._token_getter(self.config.keep_keyring_service, email)
                )
            except Exception:
                has_token = False

        return {
            "backend": self.backend_name,
            "writable": self.is_writable,
            "email_configured": bool(email),
            "credential_stored": has_token,
            "keyring_service": self.config.keep_keyring_service,
            "ready": bool(email and has_token),
            "setup_hint": (
                None
                if (email and has_token)
                else "Set GOOGLE_KEEP_EMAIL and run 'keep-to-blogger-cli setup-keep' in Terminal."
            ),
        }

    def _ensure_authenticated(self) -> Any:
        if self._keep is not None and self._authenticated:
            return self._keep

        if not self.config.keep_email:
            raise KeepAuthError(
                "GOOGLE_KEEP_EMAIL is not configured. Set it in your plugin configuration and run "
                "'keep-to-blogger-cli setup-keep' in Terminal."
            )

        master_token = self._token_getter(
            self.config.keep_keyring_service, self.config.keep_email
        )
        if not master_token:
            raise KeepAuthError(
                f"No Google Keep Master Token found in your OS credential store for "
                f"'{self.config.keep_email}' (service '{self.config.keep_keyring_service}'). "
                "Run 'keep-to-blogger-cli setup-keep' in Terminal."
            )

        keep = self._keep if self._keep is not None else gkeepapi.Keep()
        try:
            keep.authenticate(self.config.keep_email, master_token)
            keep.sync()
        except Exception as exc:
            raise KeepAuthError(
                f"Google Keep authentication/sync failed ({exc}). "
                "Your Master Token may have expired — run 'keep-to-blogger-cli setup-keep' to refresh it."
            ) from exc

        self._keep = keep
        self._authenticated = True
        return keep

    def _ensure_labels(self, keep: Any, label_names: list[str] | None) -> list[Any]:
        if not label_names:
            return []
        resolved: list[Any] = []
        for raw_name in label_names:
            clean = raw_name.strip()
            if not clean:
                continue
            label = keep.findLabel(clean)
            if label is None:
                label = keep.createLabel(clean)
            resolved.append(label)
        return resolved

    def _create_chunked_notes(
        self,
        keep: Any,
        title: str,
        chunks: list[str],
        labels: list[str] | None,
        pinned: bool,
    ) -> dict[str, Any]:
        label_objs = self._ensure_labels(keep, labels)
        created_notes: list[dict[str, Any]] = []
        total = len(chunks)
        for idx, chunk in enumerate(chunks, start=1):
            note_title = format_chunk_title(title, idx, total)
            note = keep.createNote(note_title, chunk)
            note.pinned = bool(pinned)
            for lbl in label_objs:
                note.labels.add(lbl)
            created_notes.append(
                {
                    "note_id": str(note.id),
                    "title": str(note.title),
                    "char_count": len(chunk),
                }
            )
        keep.sync()
        return {
            "status": "created",
            "backend": self.backend_name,
            "type": "note",
            "chunk_count": total,
            "labels": [lbl.name for lbl in label_objs],
            "notes": created_notes,
        }

    def create_note(
        self,
        title: str,
        text: str,
        labels: list[str] | None = None,
        pinned: bool = False,
    ) -> dict[str, Any]:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("title must not be empty.")
        keep = self._ensure_authenticated()
        chunks = chunk_text(text, max_chars=self.config.keep_max_note_chars)
        return self._create_chunked_notes(keep, clean_title, chunks, labels, pinned)

    def create_checklist(
        self,
        title: str,
        items: list[tuple[str, bool]],
        labels: list[str] | None = None,
        pinned: bool = False,
    ) -> dict[str, Any]:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("title must not be empty.")
        if not items:
            raise ValueError("items must contain at least one checklist entry.")

        keep = self._ensure_authenticated()
        label_objs = self._ensure_labels(keep, labels)

        glist = keep.createList(format_chunk_title(clean_title, 1, 1), items)
        glist.pinned = bool(pinned)
        for lbl in label_objs:
            glist.labels.add(lbl)

        keep.sync()
        return {
            "status": "created",
            "backend": self.backend_name,
            "type": "list",
            "chunk_count": 1,
            "labels": [lbl.name for lbl in label_objs],
            "notes": [
                {
                    "note_id": str(glist.id),
                    "title": str(glist.title),
                    "item_count": len(items),
                }
            ],
        }

    def import_parsed_document(
        self,
        doc: ParsedDocument,
        pinned: bool = False,
    ) -> dict[str, Any]:
        if doc.checklist_items:
            result = self.create_checklist(
                title=doc.title,
                items=doc.checklist_items,
                labels=doc.labels,
                pinned=pinned,
            )
        else:
            keep = self._ensure_authenticated()
            result = self._create_chunked_notes(
                keep, doc.title, doc.chunks, doc.labels, pinned
            )

        result["source_path"] = doc.source_path
        result["file_type"] = doc.file_type
        result["markdown_mode"] = doc.markdown_mode
        if doc.warnings:
            result["warnings"] = doc.warnings
        return result

    def list_notes(
        self,
        label: str | None = None,
        query: str | None = None,
        include_archived: bool = False,
        limit: int = 25,
    ) -> dict[str, Any]:
        keep = self._ensure_authenticated()
        keep.sync()
        serialized = [_serialize_gkeep_note(note, include_body=False) for note in keep.all()]
        res = _filter_and_slice_notes(
            serialized,
            label=label,
            query=query,
            include_archived=include_archived,
            limit=limit,
        )
        res["backend"] = self.backend_name
        return res

    def get_note(self, note_id: str) -> dict[str, Any]:
        clean_id = note_id.strip()
        if not clean_id:
            raise ValueError("note_id must not be empty.")
        keep = self._ensure_authenticated()
        keep.sync()
        note = keep.get(clean_id)
        if note is None:
            raise KeyError(f"Google Keep note '{clean_id}' was not found.")
        payload = _serialize_gkeep_note(note, include_body=True)
        payload.pop("trashed", None)
        payload["backend"] = self.backend_name
        return payload

    def tag_note_drafted(
        self,
        note_id: str,
        blog_name: str,
        dashboard_url: str,
        post_id: str,
        draft_label: str = "blogger-draft",
    ) -> dict[str, Any]:
        clean_id = note_id.strip()
        clean_url = dashboard_url.strip()
        clean_post_id = post_id.strip()
        clean_blog = blog_name.strip() or "Blogger"
        if not clean_id:
            raise ValueError("note_id must not be empty.")
        if not clean_url or not clean_post_id:
            raise ValueError("dashboard_url and post_id must not be empty.")

        keep = self._ensure_authenticated()
        keep.sync()
        note = keep.get(clean_id)
        if note is None:
            raise KeyError(f"Google Keep note '{clean_id}' was not found.")

        label_objs = self._ensure_labels(keep, [draft_label])
        for lbl in label_objs:
            note.labels.add(lbl)

        marker = f"Blogger Draft ({clean_blog}): {clean_url} (post_id: {clean_post_id})"
        if hasattr(note, "items") and isinstance(getattr(note, "items", None), list):
            existing_texts = [str(getattr(item, "text", "")) for item in note.items]
            if not any(clean_post_id in txt for txt in existing_texts):
                note.add(marker, True)
        else:
            current_text = str(getattr(note, "text", "") or "")
            if clean_post_id not in current_text:
                separator = "\n\n" if current_text.strip() else ""
                note.text = f"{current_text.rstrip()}{separator}{marker}"

        keep.sync()
        return {
            "status": "updated",
            "backend": self.backend_name,
            "note_id": str(note.id),
            "title": str(getattr(note, "title", "") or ""),
            "labels": _gkeep_labels(note),
            "dashboard_url": clean_url,
            "post_id": clean_post_id,
        }


# ---------------------------------------------------------------------------
# Backend 2: takeout_local (Official Google Takeout export folder, read-only)
# ---------------------------------------------------------------------------


def _parse_takeout_json(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    if not any(
        key in payload
        for key in ("textContent", "listContent", "title", "isTrashed", "isArchived", "isPinned")
    ):
        return None

    list_content = payload.get("listContent") or []
    is_list = bool(list_content)
    items: list[dict[str, Any]] = []
    if is_list:
        lines: list[str] = []
        for entry in list_content:
            text_val = str(entry.get("text", "") or "")
            checked = bool(entry.get("isChecked", False))
            items.append({"text": text_val, "checked": checked})
            marker = "[x]" if checked else "[ ]"
            lines.append(f"- {marker} {text_val}")
        body_text = "\n".join(lines)
    else:
        body_text = str(payload.get("textContent", "") or "")

    labels = sorted(
        [
            str(lbl.get("name", "")).strip()
            for lbl in (payload.get("labels") or [])
            if str(lbl.get("name", "")).strip()
        ],
        key=lambda s: s.lower(),
    )

    return {
        "note_id": path.stem,
        "title": str(payload.get("title", "") or ""),
        "type": "list" if is_list else "note",
        "labels": labels,
        "pinned": bool(payload.get("isPinned", False)),
        "archived": bool(payload.get("isArchived", False)),
        "trashed": bool(payload.get("isTrashed", False)),
        "attachment_count": len(payload.get("attachments") or []),
        "text": body_text,
        "items": items if is_list else None,
        "_search_text": body_text,
        "source_file": str(path),
    }


def _parse_takeout_html(path: Path) -> dict[str, Any] | None:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    soup = BeautifulSoup(raw, "html.parser")
    note_div = soup.select_one("div.note")
    if note_div is None:
        return None

    classes = set(note_div.get("class") or [])
    title_el = note_div.select_one(".title")
    title = title_el.get_text(" ", strip=True) if title_el else path.stem

    labels = sorted(
        {
            el.get_text(" ", strip=True)
            for el in note_div.select(".label-name")
            if el.get_text(" ", strip=True)
        },
        key=lambda s: s.lower(),
    )

    list_items_els = note_div.select("ul.list > li.listitem")
    is_list = bool(list_items_els)
    items: list[dict[str, Any]] = []
    if is_list:
        lines: list[str] = []
        for li in list_items_els:
            li_classes = set(li.get("class") or [])
            checked = "checked" in li_classes
            text_el = li.select_one(".text") or li
            item_text = text_el.get_text(" ", strip=True)
            items.append({"text": item_text, "checked": checked})
            lines.append(f"- {'[x]' if checked else '[ ]'} {item_text}")
        body_text = "\n".join(lines)
    else:
        content_el = note_div.select_one(".content")
        body_text = content_el.get_text("\n", strip=True) if content_el else ""

    return {
        "note_id": path.stem,
        "title": title,
        "type": "list" if is_list else "note",
        "labels": labels,
        "pinned": bool(note_div.select_one(".pinned") or "pinned" in classes),
        "archived": bool(note_div.select_one(".archived") or "archived" in classes),
        "trashed": bool(note_div.select_one(".trashed") or "trashed" in classes),
        "attachment_count": len(note_div.select(".attachments img, .attachments audio")),
        "text": body_text,
        "items": items if is_list else None,
        "_search_text": body_text,
        "source_file": str(path),
    }


class TakeoutLocalBackend(KeepBackend):
    """Official, read-only local Google Takeout Keep export reader."""

    backend_name = "takeout_local"
    is_writable = False

    def __init__(self, config: PluginConfig) -> None:
        self.config = config

    def _require_takeout_dir(self) -> Path:
        takeout_dir = self.config.keep_takeout_dir
        if takeout_dir is None:
            raise KeepAuthError(
                "KEEP_TAKEOUT_DIR is not configured. Export Keep via https://takeout.google.com/ "
                "and set KEEP_TAKEOUT_DIR to your extracted Keep folder."
            )
        resolved = takeout_dir.expanduser()
        if not resolved.exists() or not resolved.is_dir():
            raise KeepAuthError(
                f"KEEP_TAKEOUT_DIR directory not found: '{resolved}'."
            )
        return resolved

    def _load_all_notes(self) -> list[dict[str, Any]]:
        root = self._require_takeout_dir()
        notes: list[dict[str, Any]] = []
        seen_stems: set[str] = set()

        for json_path in sorted(root.glob("*.json")):
            parsed = _parse_takeout_json(json_path)
            if parsed is not None:
                seen_stems.add(json_path.stem)
                notes.append(parsed)

        for html_path in sorted(root.glob("*.html")):
            if html_path.stem in seen_stems:
                continue
            parsed = _parse_takeout_html(html_path)
            if parsed is not None:
                notes.append(parsed)

        return notes

    def status(self) -> dict[str, Any]:
        takeout_dir = self.config.keep_takeout_dir
        exists = bool(takeout_dir and takeout_dir.expanduser().is_dir())
        note_count = len(self._load_all_notes()) if exists else 0
        return {
            "backend": self.backend_name,
            "writable": self.is_writable,
            "takeout_dir": str(takeout_dir) if takeout_dir else "",
            "ready": exists,
            "note_count": note_count,
            "setup_hint": (
                None
                if exists
                else "Set KEEP_TAKEOUT_DIR to an extracted Google Takeout Keep folder."
            ),
        }

    def list_notes(
        self,
        label: str | None = None,
        query: str | None = None,
        include_archived: bool = False,
        limit: int = 25,
    ) -> dict[str, Any]:
        notes = self._load_all_notes()
        res = _filter_and_slice_notes(
            notes,
            label=label,
            query=query,
            include_archived=include_archived,
            limit=limit,
        )
        res["backend"] = self.backend_name
        return res

    def get_note(self, note_id: str) -> dict[str, Any]:
        clean_id = note_id.strip()
        if not clean_id:
            raise ValueError("note_id must not be empty.")
        for note in self._load_all_notes():
            if note["note_id"] == clean_id:
                result = {
                    "note_id": note["note_id"],
                    "title": note["title"],
                    "type": note["type"],
                    "labels": note["labels"],
                    "pinned": note["pinned"],
                    "archived": note["archived"],
                    "attachment_count": note["attachment_count"],
                    "text": note["text"],
                    "source_file": note["source_file"],
                    "backend": self.backend_name,
                }
                if note["items"] is not None:
                    result["items"] = note["items"]
                return result
        raise KeyError(f"Google Takeout Keep note '{clean_id}' was not found.")

    def _read_only_error(self, operation: str) -> KeepBackendReadOnlyError:
        return KeepBackendReadOnlyError(
            f"Cannot perform '{operation}' because KEEP_BACKEND='takeout_local' is read-only. "
            "Use KEEP_BACKEND='gkeepapi' (personal Gmail) or 'workspace_api' (Google Workspace) "
            "to write notes into Google Keep."
        )

    def create_note(
        self,
        title: str,
        text: str,
        labels: list[str] | None = None,
        pinned: bool = False,
    ) -> dict[str, Any]:
        raise self._read_only_error("create_note")

    def create_checklist(
        self,
        title: str,
        items: list[tuple[str, bool]],
        labels: list[str] | None = None,
        pinned: bool = False,
    ) -> dict[str, Any]:
        raise self._read_only_error("create_checklist")

    def import_parsed_document(
        self,
        doc: ParsedDocument,
        pinned: bool = False,
    ) -> dict[str, Any]:
        raise self._read_only_error("import_parsed_document")

    def tag_note_drafted(
        self,
        note_id: str,
        blog_name: str,
        dashboard_url: str,
        post_id: str,
        draft_label: str = "blogger-draft",
    ) -> dict[str, Any]:
        return {
            "status": "skipped",
            "backend": self.backend_name,
            "note_id": note_id,
            "reason": "takeout_local backend is read-only; source Keep note was not modified.",
        }


# ---------------------------------------------------------------------------
# Backend 3: workspace_api (Official Google Keep API v1 for Google Workspace)
# ---------------------------------------------------------------------------


def _serialize_workspace_note(note: dict[str, Any], include_body: bool = False) -> dict[str, Any]:
    body = note.get("body") or {}
    text_section = body.get("text")
    list_section = body.get("list")

    is_list = list_section is not None
    items: list[dict[str, Any]] = []
    if is_list:
        raw_items = list_section.get("listItems") or []
        lines: list[str] = []
        for entry in raw_items:
            item_text = str(((entry.get("text") or {}).get("text")) or "")
            checked = bool(entry.get("checked", False))
            items.append({"text": item_text, "checked": checked})
            lines.append(f"- {'[x]' if checked else '[ ]'} {item_text}")
        body_text = "\n".join(lines)
    else:
        body_text = str((text_section or {}).get("text") or "")

    payload: dict[str, Any] = {
        "note_id": str(note.get("name", "")),
        "title": str(note.get("title", "") or ""),
        "type": "list" if is_list else "note",
        "labels": [],
        "pinned": False,
        "archived": False,
        "trashed": bool(note.get("trashed", False)),
        "attachment_count": len(note.get("attachments") or []),
    }
    if include_body:
        payload["text"] = body_text
        if is_list:
            payload["items"] = items
    else:
        payload["_search_text"] = body_text
        payload["snippet"] = _make_snippet(body_text)
    return payload


class WorkspaceKeepApiBackend(KeepBackend):
    """Official Google Workspace Keep API v1 backend (Domain-Wide Delegation)."""

    backend_name = "workspace_api"
    is_writable = True

    def __init__(self, config: PluginConfig, service: Any | None = None) -> None:
        self.config = config
        self._service = service

    def status(self) -> dict[str, Any]:
        sa_exists = self.config.keep_workspace_sa_path.exists()
        email_ok = bool(self.config.keep_email)
        return {
            "backend": self.backend_name,
            "writable": self.is_writable,
            "service_account_path": str(self.config.keep_workspace_sa_path),
            "service_account_found": sa_exists,
            "email_configured": email_ok,
            "ready": bool(sa_exists and email_ok),
            "setup_hint": (
                None
                if (sa_exists and email_ok)
                else (
                    "Place your Google Workspace Domain-Wide Delegation Service Account JSON at "
                    f"'{self.config.keep_workspace_sa_path}' and set GOOGLE_KEEP_EMAIL."
                )
            ),
        }

    def _get_service(self) -> Any:
        if self._service is not None:
            return self._service

        sa_path = self.config.keep_workspace_sa_path
        if not sa_path.exists():
            raise KeepAuthError(
                f"Workspace Keep Service Account JSON not found at '{sa_path}'."
            )
        if not self.config.keep_email:
            raise KeepAuthError(
                "GOOGLE_KEEP_EMAIL is required for workspace_api Domain-Wide Delegation impersonation."
            )

        creds = google.oauth2.service_account.Credentials.from_service_account_file(
            str(sa_path),
            scopes=WORKSPACE_KEEP_SCOPES,
        ).with_subject(self.config.keep_email)
        self._service = build("keep", "v1", credentials=creds, cache_discovery=False)
        return self._service

    def list_notes(
        self,
        label: str | None = None,
        query: str | None = None,
        include_archived: bool = False,
        limit: int = 25,
    ) -> dict[str, Any]:
        service = self._get_service()
        collected: list[dict[str, Any]] = []
        page_token: str | None = None
        clamped_limit = max(1, min(int(limit), 200))

        while len(collected) < clamped_limit:
            kwargs: dict[str, Any] = {"pageSize": min(100, clamped_limit)}
            if page_token:
                kwargs["pageToken"] = page_token
            response = service.notes().list(**kwargs).execute()
            for raw_note in response.get("notes") or []:
                collected.append(_serialize_workspace_note(raw_note, include_body=False))
            page_token = response.get("nextPageToken")
            if not page_token:
                break

        res = _filter_and_slice_notes(
            collected,
            label=label,
            query=query,
            include_archived=include_archived,
            limit=clamped_limit,
        )
        res["backend"] = self.backend_name
        return res

    def get_note(self, note_id: str) -> dict[str, Any]:
        clean_id = note_id.strip()
        if not clean_id:
            raise ValueError("note_id must not be empty.")
        resource_name = clean_id if clean_id.startswith("notes/") else f"notes/{clean_id}"
        service = self._get_service()
        raw_note = service.notes().get(name=resource_name).execute()
        payload = _serialize_workspace_note(raw_note, include_body=True)
        payload.pop("trashed", None)
        payload["backend"] = self.backend_name
        return payload

    def create_note(
        self,
        title: str,
        text: str,
        labels: list[str] | None = None,
        pinned: bool = False,
    ) -> dict[str, Any]:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("title must not be empty.")

        service = self._get_service()
        chunks = chunk_text(text, max_chars=self.config.keep_max_note_chars)
        total = len(chunks)
        created_notes: list[dict[str, Any]] = []

        for idx, chunk in enumerate(chunks, start=1):
            note_title = format_chunk_title(clean_title, idx, total)
            created = (
                service.notes()
                .create(
                    body={
                        "title": note_title,
                        "body": {"text": {"text": chunk}},
                    }
                )
                .execute()
            )
            created_notes.append(
                {
                    "note_id": str(created.get("name", "")),
                    "title": str(created.get("title", note_title)),
                    "char_count": len(chunk),
                }
            )

        result: dict[str, Any] = {
            "status": "created",
            "backend": self.backend_name,
            "type": "note",
            "chunk_count": total,
            "labels": [],
            "notes": created_notes,
        }
        if labels:
            result["warnings"] = [
                "Official Google Keep API v1 does not support assigning personal Keep labels via notes.create."
            ]
        return result

    def create_checklist(
        self,
        title: str,
        items: list[tuple[str, bool]],
        labels: list[str] | None = None,
        pinned: bool = False,
    ) -> dict[str, Any]:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("title must not be empty.")
        if not items:
            raise ValueError("items must contain at least one checklist entry.")

        service = self._get_service()
        note_title = format_chunk_title(clean_title, 1, 1)
        created = (
            service.notes()
            .create(
                body={
                    "title": note_title,
                    "body": {
                        "list": {
                            "listItems": [
                                {"text": {"text": txt}, "checked": bool(checked)}
                                for txt, checked in items
                            ]
                        }
                    },
                }
            )
            .execute()
        )
        result: dict[str, Any] = {
            "status": "created",
            "backend": self.backend_name,
            "type": "list",
            "chunk_count": 1,
            "labels": [],
            "notes": [
                {
                    "note_id": str(created.get("name", "")),
                    "title": str(created.get("title", note_title)),
                    "item_count": len(items),
                }
            ],
        }
        if labels:
            result["warnings"] = [
                "Official Google Keep API v1 does not support assigning personal Keep labels via notes.create."
            ]
        return result

    def import_parsed_document(
        self,
        doc: ParsedDocument,
        pinned: bool = False,
    ) -> dict[str, Any]:
        if doc.checklist_items:
            result = self.create_checklist(
                title=doc.title,
                items=doc.checklist_items,
                labels=doc.labels,
                pinned=pinned,
            )
        else:
            joined = "\n\n".join(doc.chunks)
            result = self.create_note(
                title=doc.title,
                text=joined,
                labels=doc.labels,
                pinned=pinned,
            )

        result["source_path"] = doc.source_path
        result["file_type"] = doc.file_type
        result["markdown_mode"] = doc.markdown_mode
        if doc.warnings:
            result.setdefault("warnings", []).extend(doc.warnings)
        return result

    def tag_note_drafted(
        self,
        note_id: str,
        blog_name: str,
        dashboard_url: str,
        post_id: str,
        draft_label: str = "blogger-draft",
    ) -> dict[str, Any]:
        return {
            "status": "unsupported",
            "backend": self.backend_name,
            "note_id": note_id,
            "message": (
                "Official Google Keep API v1 does not expose a note-patching or label-mutation endpoint; "
                "source Keep note was left unchanged."
            ),
        }


def create_keep_backend(config: PluginConfig) -> KeepBackend:
    """Instantiate the configured Google Keep backend."""
    backend = config.keep_backend.strip().lower()
    if backend not in VALID_KEEP_BACKENDS:
        valid = ", ".join(sorted(VALID_KEEP_BACKENDS))
        raise ValueError(
            f"Unsupported KEEP_BACKEND '{config.keep_backend}'. Choose one of: {valid}."
        )
    if backend == "gkeepapi":
        return GKeepApiBackend(config)
    if backend == "takeout_local":
        return TakeoutLocalBackend(config)
    return WorkspaceKeepApiBackend(config)
