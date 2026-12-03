"""End-to-end stdio MCP protocol test and zero-personal-data privacy scan."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path


def _send_jsonrpc(proc: subprocess.Popen[str], message: dict) -> None:
    assert proc.stdin is not None
    proc.stdin.write(json.dumps(message) + "\n")
    proc.stdin.flush()


def _read_jsonrpc(proc: subprocess.Popen[str]) -> dict:
    assert proc.stdout is not None
    line = proc.stdout.readline()
    assert line, "Expected JSON-RPC response line from MCP server stdout."
    return json.loads(line)


def test_mcp_stdio_initialize_list_and_offline_tools(tmp_path: Path) -> None:
    server_root = Path(__file__).resolve().parents[1]
    sample_md = tmp_path / "idea.md"
    sample_md.write_text(
        "---\n"
        "tags: [blog-ideas]\n"
        "---\n\n"
        "# Sample Note\n\n"
        "Short **clean** preview text.\n",
        encoding="utf-8",
    )

    env = os.environ.copy()
    env["PYTHONPATH"] = str(server_root / "src")
    env["KEEP_ALLOWED_DIRS"] = str(tmp_path)
    env["KEEP_TO_BLOGGER_DATA_DIR"] = str(tmp_path / "data")

    proc = subprocess.Popen(
        [sys.executable, "-m", "keep_to_blogger_mcp.server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=str(server_root),
        env=env,
    )

    try:
        _send_jsonrpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest", "version": "1.0.0"},
                },
            },
        )
        init_resp = _read_jsonrpc(proc)
        assert init_resp["id"] == 1
        assert init_resp["result"]["serverInfo"]["name"] == "keep-to-blogger-mcp"

        _send_jsonrpc(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})

        _send_jsonrpc(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        list_resp = _read_jsonrpc(proc)
        tool_names = {t["name"] for t in list_resp["result"]["tools"]}
        expected_tools = {
            "doctor_check",
            "preview_file_import",
            "import_file_to_keep",
            "import_folder_to_keep",
            "create_keep_note",
            "list_keep_notes",
            "get_keep_note",
            "tag_keep_note_drafted",
            "list_user_blogs",
            "resolve_blog_by_url",
            "get_blog_context",
            "preview_blogger_draft_html",
            "create_blogger_draft",
            "list_blogger_drafts",
            "update_blogger_draft",
        }
        assert expected_tools == tool_names
        assert "publish_blogger_draft" not in tool_names
        assert "revert_blogger_post_to_draft" not in tool_names

        _send_jsonrpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "doctor_check", "arguments": {}},
            },
        )
        doc_resp = _read_jsonrpc(proc)
        assert doc_resp["result"].get("isError") is not True
        assert "keep-to-blogger-mcp" in doc_resp["result"]["content"][0]["text"]

        _send_jsonrpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "preview_file_import",
                    "arguments": {"file_path": str(sample_md)},
                },
            },
        )
        prev_resp = _read_jsonrpc(proc)
        assert prev_resp["result"].get("isError") is not True
        assert "Sample Note" in prev_resp["result"]["content"][0]["text"]

        _send_jsonrpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "import_folder_to_keep",
                    "arguments": {"dir_path": str(tmp_path), "dry_run": True},
                },
            },
        )
        folder_resp = _read_jsonrpc(proc)
        assert folder_resp["result"].get("isError") is not True
        assert '"dry_run": true' in folder_resp["result"]["content"][0]["text"].lower()

        _send_jsonrpc(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {
                    "name": "preview_blogger_draft_html",
                    "arguments": {"content": "## Hello\n\nA **bold** test."},
                },
            },
        )
        html_resp = _read_jsonrpc(proc)
        assert html_resp["result"].get("isError") is not True
        assert "<strong>bold</strong>" in html_resp["result"]["content"][0]["text"]
    finally:
        if proc.stdin:
            proc.stdin.close()
        proc.wait(timeout=5)


def test_plugin_bundle_has_zero_personal_data_or_secrets() -> None:
    plugin_root = Path(__file__).resolve().parents[2]
    pii_and_secret_patterns = [
        ("macOS home directory path", re.compile(r"/Users/[A-Za-z0-9._-]+/")),
        ("Linux home directory path", re.compile(r"/home/[A-Za-z0-9._-]+/")),
        ("Personal Gmail address", re.compile(r"[A-Za-z0-9._%+-]+" + r"@gmail\.com\b", re.IGNORECASE)),
        ("Hardcoded Blogger Blog ID", re.compile(r"\b\d{15,22}\b")),
        ("Keep Master Token", re.compile(r"aas_" + r"et/[A-Za-z0-9_=-]{25,}")),
        ("Google OAuth cookie", re.compile(r"oauth2_" + r"4/[A-Za-z0-9_=-]{25,}")),
        ("Google OAuth client secret", re.compile(r"GOC" + r"SPX-[A-Za-z0-9_-]{20,}")),
        ("Google API key", re.compile(r"AI" + r"za[0-9A-Za-z_-]{30,}")),
        ("Private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE " + r"KEY-----")),
    ]
    skip_dirs = {".git", ".venv", "__pycache__", ".pytest_cache", "dist", "build"}

    for path in plugin_root.rglob("*"):
        if any(part in skip_dirs for part in path.parts) or not path.is_file():
            continue
        if path.suffix.lower() in {".png", ".jpg", ".pyc", ".whl"}:
            continue
        content = path.read_text(encoding="utf-8", errors="replace")
        for label, pattern in pii_and_secret_patterns:
            assert not pattern.search(content), (
                f"Found potential {label} in {path}"
            )


def test_plugin_bundle_has_zero_monetisation_or_promo_elements() -> None:
    plugin_root = Path(__file__).resolve().parents[2]
    this_file = Path(__file__).resolve()
    funding_file = plugin_root / ".github" / "FUNDING.yml"
    assert not funding_file.exists(), (
        f"Remove {funding_file} so the repository carries no funding/sponsorship metadata."
    )

    non_commercial_patterns = [
        ("GitHub Sponsors link", re.compile(r"github\.com/sponsors/", re.IGNORECASE)),
        ("Tip/donation platform link", re.compile(r"(?:ko-fi\.com|buymeacoffee\.com|patreon\.com|opencollective\.com|paypal\.me)", re.IGNORECASE)),
        ("Paid storefront link", re.compile(r"(?:gumroad\.com|lemonsqueezy\.com|paddle\.com|stripe\.com/pay)", re.IGNORECASE)),
        ("External blog/channel promo link", re.compile(r"(?:curatedtech\.au|youtube\.com/@)", re.IGNORECASE)),
        ("External badge tracker", re.compile(r"img\.shields\.io", re.IGNORECASE)),
    ]
    skip_dirs = {".git", ".venv", "__pycache__", ".pytest_cache", "dist", "build"}

    for path in plugin_root.rglob("*"):
        if any(part in skip_dirs for part in path.parts) or not path.is_file():
            continue
        if path.resolve() == this_file:
            continue
        if path.suffix.lower() in {".png", ".jpg", ".pyc", ".whl"}:
            continue
        content = path.read_text(encoding="utf-8", errors="replace")
        for label, pattern in non_commercial_patterns:
            assert not pattern.search(content), (
                f"Found {label} in {path}"
            )
