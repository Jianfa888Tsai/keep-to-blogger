"""Unit tests for all three KeepBackend implementations."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from keep_to_blogger_mcp.config import PluginConfig
from keep_to_blogger_mcp.keep_backend import (
    GKeepApiBackend,
    KeepAuthError,
    KeepBackendReadOnlyError,
    TakeoutLocalBackend,
    WorkspaceKeepApiBackend,
)
from keep_to_blogger_mcp.parsers import ParsedDocument


class _FakeLabel:
    def __init__(self, name: str) -> None:
        self.name = name


class _FakeLabelCollection:
    def __init__(self) -> None:
        self._items: list[_FakeLabel] = []

    def add(self, label: _FakeLabel) -> None:
        if all(existing.name != label.name for existing in self._items):
            self._items.append(label)

    def all(self) -> list[_FakeLabel]:
        return list(self._items)


class _FakeListItem:
    def __init__(self, text: str, checked: bool) -> None:
        self.text = text
        self.checked = checked


class _FakeNote:
    def __init__(self, note_id: str, title: str, text: str) -> None:
        self.id = note_id
        self.title = title
        self.text = text
        self.labels = _FakeLabelCollection()
        self.pinned = False
        self.archived = False
        self.trashed = False
        self.deleted = False
        self.blobs: list[Any] = []


class _FakeList:
    def __init__(self, note_id: str, title: str, items: list[tuple[str, bool]]) -> None:
        self.id = note_id
        self.title = title
        self.items = [_FakeListItem(t, c) for t, c in items]
        self.labels = _FakeLabelCollection()
        self.pinned = False
        self.archived = False
        self.trashed = False
        self.deleted = False
        self.blobs: list[Any] = []

    def add(self, text: str, checked: bool = False) -> _FakeListItem:
        item = _FakeListItem(text, checked)
        self.items.append(item)
        return item


class _FakeKeep:
    def __init__(self) -> None:
        self._notes: list[Any] = []
        self._labels: dict[str, _FakeLabel] = {}
        self.sync_calls = 0

    def authenticate(self, email: str, master_token: str) -> None:
        self.auth = (email, master_token)

    def sync(self) -> None:
        self.sync_calls += 1

    def findLabel(self, name: str) -> _FakeLabel | None:
        return self._labels.get(name)

    def createLabel(self, name: str) -> _FakeLabel:
        label = _FakeLabel(name)
        self._labels[name] = label
        return label

    def createNote(self, title: str, text: str) -> _FakeNote:
        note = _FakeNote(f"note-{len(self._notes) + 1}", title, text)
        self._notes.append(note)
        return note

    def createList(self, title: str, items: list[tuple[str, bool]]) -> _FakeList:
        glist = _FakeList(f"list-{len(self._notes) + 1}", title, items)
        self._notes.append(glist)
        return glist

    def all(self) -> list[Any]:
        return list(self._notes)

    def get(self, note_id: str) -> Any | None:
        for note in self._notes:
            if note.id == note_id:
                return note
        return None


def _make_config(
    tmp_path: Path,
    backend: str = "gkeepapi",
    takeout_dir: Path | None = None,
    max_chars: int = 18500,
) -> PluginConfig:
    return PluginConfig(
        data_dir=tmp_path,
        keep_backend=backend,
        keep_email="user@example.com",
        keep_allowed_dirs=[tmp_path],
        keep_max_note_chars=max_chars,
        keep_keyring_service="keep-to-blogger-mcp",
        keep_takeout_dir=takeout_dir,
        keep_workspace_sa_path=tmp_path / "sa.json",
        blogger_default_blog_id="",
        blogger_default_blog_url="",
        blogger_client_secret_path=tmp_path / "blogger_client_secret.json",
        blogger_token_path=tmp_path / "blogger_token.json",
    )


def test_gkeepapi_chunking_checklists_tag_drafted_and_missing_keyring(tmp_path: Path) -> None:
    fake_keep = _FakeKeep()
    backend = GKeepApiBackend(
        _make_config(tmp_path, max_chars=120),
        keep_instance=fake_keep,
        token_getter=lambda svc, acct: "aas_et/fake_master_token",
    )

    long_body = ("First paragraph sentence.\n\n" * 4) + ("Second paragraph sentence.\n\n" * 4)
    created = backend.create_note(
        title="Long Note",
        text=long_body,
        labels=["ideas"],
        pinned=True,
    )
    assert created["chunk_count"] >= 2
    assert created["notes"][0]["title"] == f"Long Note (Part 1/{created['chunk_count']})"

    doc = ParsedDocument(
        source_path=str(tmp_path / "todo.md"),
        file_type="markdown",
        title="Checklist Note",
        chunks=["- [ ] One"],
        checklist_items=[("One", False), ("Two", True)],
        labels=["draft-queue"],
        total_chars=10,
        markdown_mode="clean_text",
    )
    imported = backend.import_parsed_document(doc)
    assert imported["type"] == "list"
    note_id = imported["notes"][0]["note_id"]

    tagged = backend.tag_note_drafted(
        note_id=note_id,
        blog_name="Travel Log",
        dashboard_url="https://www.blogger.com/blog/posts/999",
        post_id="555",
    )
    assert "blogger-draft" in tagged["labels"]
    # Idempotency check
    backend.tag_note_drafted(
        note_id=note_id,
        blog_name="Travel Log",
        dashboard_url="https://www.blogger.com/blog/posts/999",
        post_id="555",
    )
    fetched = backend.get_note(note_id)
    matches = [item for item in fetched["items"] if "555" in item["text"]]
    assert len(matches) == 1

    missing_backend = GKeepApiBackend(
        _make_config(tmp_path),
        keep_instance=_FakeKeep(),
        token_getter=lambda svc, acct: None,
    )
    with pytest.raises(KeepAuthError, match="OS credential store"):
        missing_backend.list_notes()


def test_takeout_local_reads_json_and_html_and_blocks_writes(tmp_path: Path) -> None:
    takeout_dir = tmp_path / "TakeoutKeep"
    takeout_dir.mkdir()

    # Paired JSON + HTML with same stem -> JSON should win without duplication
    (takeout_dir / "NoteA.json").write_text(
        json.dumps(
            {
                "title": "Travel Note",
                "textContent": "Packing tips for Tokyo.",
                "labels": [{"name": "Travel"}],
                "isPinned": True,
                "isArchived": False,
                "isTrashed": False,
            }
        ),
        encoding="utf-8",
    )
    (takeout_dir / "NoteA.html").write_text(
        '<div class="note"><div class="title">Travel Note</div><div class="content">Dup</div></div>',
        encoding="utf-8",
    )

    # Standalone HTML note
    (takeout_dir / "NoteB.html").write_text(
        '<div class="note"><div class="title">Checklist HTML</div>'
        '<span class="label-name">Tasks</span>'
        '<ul class="list"><li class="listitem checked"><span class="text">Done</span></li></ul>'
        "</div>",
        encoding="utf-8",
    )

    # Trashed & Archived notes should be filtered out by default
    (takeout_dir / "Trashed.json").write_text(
        json.dumps({"title": "Trash", "textContent": "Old", "isTrashed": True}),
        encoding="utf-8",
    )
    (takeout_dir / "Archived.json").write_text(
        json.dumps({"title": "Archive", "textContent": "Stored", "isArchived": True}),
        encoding="utf-8",
    )

    backend = TakeoutLocalBackend(_make_config(tmp_path, backend="takeout_local", takeout_dir=takeout_dir))
    assert backend.status()["ready"] is True

    listed = backend.list_notes()
    assert listed["count"] == 2
    assert listed["notes"][0]["note_id"] == "NoteA"

    with_archived = backend.list_notes(include_archived=True)
    assert with_archived["count"] == 3

    note_b = backend.get_note("NoteB")
    assert note_b["type"] == "list"
    assert note_b["labels"] == ["Tasks"]

    with pytest.raises(KeepBackendReadOnlyError, match="read-only"):
        backend.create_note("Test", "Body")


class _FakeExec:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def execute(self) -> dict[str, Any]:
        return self._payload


class _FakeWorkspaceNotes:
    def __init__(self) -> None:
        self.notes = [
            {
                "name": "notes/n1",
                "title": "Workspace Idea",
                "trashed": False,
                "body": {"text": {"text": "Official Keep v1 body."}},
            }
        ]

    def list(self, **kwargs: Any) -> _FakeExec:
        return _FakeExec({"notes": self.notes})

    def get(self, name: str) -> _FakeExec:
        for n in self.notes:
            if n["name"] == name:
                return _FakeExec(n)
        raise KeyError(name)

    def create(self, body: dict[str, Any]) -> _FakeExec:
        created = {
            "name": f"notes/n{len(self.notes) + 1}",
            "title": body.get("title", ""),
            "trashed": False,
            "body": body.get("body", {}),
        }
        self.notes.append(created)
        return _FakeExec(created)


class _FakeWorkspaceService:
    def __init__(self) -> None:
        self._notes = _FakeWorkspaceNotes()

    def notes(self) -> _FakeWorkspaceNotes:
        return self._notes


def test_workspace_keep_api_backend_mocked(tmp_path: Path) -> None:
    backend = WorkspaceKeepApiBackend(
        _make_config(tmp_path, backend="workspace_api"),
        service=_FakeWorkspaceService(),
    )
    listed = backend.list_notes()
    assert listed["count"] == 1
    assert listed["notes"][0]["note_id"] == "notes/n1"

    fetched = backend.get_note("n1")
    assert fetched["text"] == "Official Keep v1 body."

    created = backend.create_note("New Workspace Note", "Body text", labels=["ignored-label"])
    assert created["status"] == "created"
    assert created["warnings"]

    tagged = backend.tag_note_drafted("notes/n1", "Blog", "https://www.blogger.com/blog/posts/1", "p1")
    assert tagged["status"] == "unsupported"
