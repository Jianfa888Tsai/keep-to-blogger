"""Unit tests for keep_to_blogger_mcp.security."""

from __future__ import annotations

from pathlib import Path

import pytest

from keep_to_blogger_mcp.security import validate_allowed_dir, validate_allowed_path


def test_validate_allowed_path_and_dir_accept_inside_allowlist(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    nested = allowed / "sub"
    nested.mkdir(parents=True)
    target = nested / "note.md"
    target.write_text("# Hello", encoding="utf-8")

    assert validate_allowed_path(str(target), [allowed]) == target.resolve()
    assert validate_allowed_dir(str(nested), [allowed]) == nested.resolve()


def test_validate_allowed_path_rejects_outside_and_traversal(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("secret", encoding="utf-8")

    with pytest.raises(PermissionError, match="outside KEEP_ALLOWED_DIRS"):
        validate_allowed_path(str(outside), [allowed])

    traversal = f"{allowed}/../secret.txt"
    with pytest.raises(PermissionError, match="outside KEEP_ALLOWED_DIRS"):
        validate_allowed_path(traversal, [allowed])

    with pytest.raises(PermissionError, match="outside KEEP_ALLOWED_DIRS"):
        validate_allowed_dir(str(tmp_path), [allowed])


def test_validate_allowed_path_rejects_symlink_escaping_allowlist(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")

    link = allowed / "escape.txt"
    link.symlink_to(outside)

    with pytest.raises(PermissionError, match="outside KEEP_ALLOWED_DIRS"):
        validate_allowed_path(str(link), [allowed])
