"""Unit tests for keep_to_blogger_mcp.config."""

from __future__ import annotations

import os
from pathlib import Path

from keep_to_blogger_mcp.config import (
    DEFAULT_ALLOWED_DIRS,
    DEFAULT_KEYRING_SERVICE,
    load_config,
    parse_allowed_dirs,
)


def test_load_config_clean_defaults_no_personal_coupling(monkeypatch) -> None:
    for var in (
        "KEEP_TO_BLOGGER_DATA_DIR",
        "PLUGIN_DATA",
        "KEEP_BACKEND",
        "GOOGLE_KEEP_EMAIL",
        "KEEP_ALLOWED_DIRS",
        "KEEP_MAX_NOTE_CHARS",
        "KEEP_KEYRING_SERVICE",
        "KEEP_TAKEOUT_DIR",
        "KEEP_WORKSPACE_SA_PATH",
        "BLOGGER_DEFAULT_BLOG_ID",
        "BLOGGER_DEFAULT_BLOG_URL",
        "BLOGGER_CLIENT_SECRET_PATH",
        "BLOGGER_TOKEN_PATH",
    ):
        monkeypatch.delenv(var, raising=False)

    cfg = load_config()
    assert cfg.keep_backend == "gkeepapi"
    assert cfg.keep_email == ""
    assert cfg.blogger_default_blog_id == ""
    assert cfg.blogger_default_blog_url == ""
    assert cfg.keep_keyring_service == DEFAULT_KEYRING_SERVICE
    assert cfg.keep_allowed_dirs == [Path(DEFAULT_ALLOWED_DIRS).expanduser()]
    assert cfg.keep_max_note_chars == 18500


def test_load_config_treats_uninterpolated_placeholders_as_unset(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("KEEP_TO_BLOGGER_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("KEEP_BACKEND", "${KEEP_BACKEND}")
    monkeypatch.setenv("GOOGLE_KEEP_EMAIL", "${GOOGLE_KEEP_EMAIL}")
    monkeypatch.setenv("KEEP_TAKEOUT_DIR", "${KEEP_TAKEOUT_DIR}")
    monkeypatch.setenv("KEEP_ALLOWED_DIRS", "${KEEP_ALLOWED_DIRS}")
    monkeypatch.setenv("BLOGGER_DEFAULT_BLOG_URL", "${BLOGGER_DEFAULT_BLOG_URL}")

    cfg = load_config()
    assert cfg.data_dir == tmp_path
    assert cfg.keep_backend == "gkeepapi"
    assert cfg.keep_email == ""
    assert cfg.keep_takeout_dir is None
    assert cfg.keep_allowed_dirs == [Path(DEFAULT_ALLOWED_DIRS).expanduser()]
    assert cfg.blogger_default_blog_url == ""


def test_load_config_treats_none_and_auto_sentinels_as_unset(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("KEEP_TO_BLOGGER_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GOOGLE_KEEP_EMAIL", " None ")
    monkeypatch.setenv("KEEP_TAKEOUT_DIR", "none")
    monkeypatch.setenv("BLOGGER_DEFAULT_BLOG_URL", "AUTO")

    cfg = load_config()
    assert cfg.keep_email == ""
    assert cfg.keep_takeout_dir is None
    assert cfg.blogger_default_blog_url == ""


def test_parse_allowed_dirs_posix_windows_comma_and_json() -> None:
    posix_dirs = parse_allowed_dirs("/tmp/alpha:/tmp/beta", path_sep=":")
    assert posix_dirs == [Path("/tmp/alpha"), Path("/tmp/beta")]

    win_dirs = parse_allowed_dirs(r"C:\Users\alice\Docs;D:\Notes", path_sep=";")
    assert [str(p) for p in win_dirs] == [r"C:\Users\alice\Docs", r"D:\Notes"]

    # Auto-detect semicolon even when running on POSIX so Windows paths stay intact
    auto_win = parse_allowed_dirs(r"C:\Users\alice\Docs;D:\Notes")
    assert [str(p) for p in auto_win] == [r"C:\Users\alice\Docs", r"D:\Notes"]

    single_win_on_posix = parse_allowed_dirs(r"C:\Users\alice\Docs")
    assert [str(p) for p in single_win_on_posix] == [r"C:\Users\alice\Docs"]

    json_dirs = parse_allowed_dirs('["/tmp/one", "~/Notes"]')
    assert json_dirs == [Path("/tmp/one"), Path("~/Notes").expanduser()]

    comma_dirs = parse_allowed_dirs("~/Docs, ~/Archive" if os.pathsep == ":" else "~/Docs, ~/Archive")
    assert comma_dirs == [Path("~/Docs").expanduser(), Path("~/Archive").expanduser()]
