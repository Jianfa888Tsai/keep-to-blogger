"""Cross-platform configuration management for keep-to-blogger-mcp."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

DEFAULT_DATA_DIR = "~/.config/keep-to-blogger"
DEFAULT_ALLOWED_DIRS = "~/Documents"
DEFAULT_KEEP_BACKEND = "gkeepapi"
VALID_KEEP_BACKENDS = {"gkeepapi", "takeout_local", "workspace_api"}
DEFAULT_MAX_NOTE_CHARS = 18500
MAX_SAFE_NOTE_CHARS = 19500
DEFAULT_KEYRING_SERVICE = "keep-to-blogger-mcp"
DEFAULT_CONTEXT_MAX_RESULTS = 100

_UNINTERPOLATED_VAR_RE = re.compile(r"^\$\{[A-Za-z0-9_]+\}$")
_WIN_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:(?:[\\/]|$)")
_OPTIONAL_URL_SENTINELS = {"none", "auto"}


def _clean_env(
    name: str,
    default: str = "",
    sentinels: set[str] | None = None,
) -> str:
    """Read an env var, treating empty strings, unexpanded ${VAR} tokens, or sentinels as unset."""
    raw = os.getenv(name, "").strip()
    if not raw or _UNINTERPOLATED_VAR_RE.match(raw):
        return default
    if sentinels and raw.lower() in sentinels:
        return default
    return raw


def parse_allowed_dirs(
    raw_dirs: str,
    path_sep: str | None = None,
) -> list[Path]:
    """Parse allowlisted directories from JSON array, OS path separator, or commas.

    Handles Windows drive-letter paths (e.g. 'C:\\Users\\alice;D:\\Notes') safely even
    when inspected on POSIX systems, and falls back to ~/Documents if empty.
    """
    cleaned = raw_dirs.strip()
    if not cleaned or _UNINTERPOLATED_VAR_RE.match(cleaned):
        return [Path(DEFAULT_ALLOWED_DIRS).expanduser()]

    parts: list[str] = []
    if cleaned.startswith("["):
        try:
            loaded = json.loads(cleaned)
        except json.JSONDecodeError:
            loaded = None
        if isinstance(loaded, list):
            parts = [str(item).strip() for item in loaded if str(item).strip()]

    if not parts:
        if path_sep is not None:
            parts = [p.strip() for p in cleaned.split(path_sep) if p.strip()]
        elif ";" in cleaned:
            parts = [p.strip() for p in cleaned.split(";") if p.strip()]
        elif _WIN_DRIVE_PREFIX_RE.match(cleaned) and os.pathsep == ":":
            # Single Windows path passed while running on POSIX: keep drive colon intact.
            parts = [cleaned]
        elif os.pathsep in cleaned:
            parts = [p.strip() for p in cleaned.split(os.pathsep) if p.strip()]
        elif "," in cleaned:
            parts = [p.strip() for p in cleaned.split(",") if p.strip()]
        else:
            parts = [cleaned]

    if not parts:
        parts = [DEFAULT_ALLOWED_DIRS]

    return [Path(part).expanduser() for part in parts]


def _normalize_optional_url(raw_url: str) -> str:
    cleaned = raw_url.strip()
    if not cleaned or _UNINTERPOLATED_VAR_RE.match(cleaned):
        return ""
    if "://" not in cleaned:
        cleaned = f"https://{cleaned}"
    return cleaned


@dataclass(frozen=True)
class PluginConfig:
    """Runtime settings for the unified Keep-to-Blogger MCP server."""

    data_dir: Path
    keep_backend: str
    keep_email: str
    keep_allowed_dirs: list[Path]
    keep_max_note_chars: int
    keep_keyring_service: str
    keep_takeout_dir: Path | None
    keep_workspace_sa_path: Path
    blogger_default_blog_id: str
    blogger_default_blog_url: str
    blogger_client_secret_path: Path
    blogger_token_path: Path
    blog_context_max_results: int = DEFAULT_CONTEXT_MAX_RESULTS


def load_config() -> PluginConfig:
    """Load configuration from environment variables and optional .env file."""
    load_dotenv()

    raw_data_dir = (
        _clean_env("KEEP_TO_BLOGGER_DATA_DIR")
        or _clean_env("PLUGIN_DATA")
        or DEFAULT_DATA_DIR
    )
    data_dir = Path(raw_data_dir).expanduser()

    keep_backend = _clean_env("KEEP_BACKEND", DEFAULT_KEEP_BACKEND).lower()
    keep_email = _clean_env("GOOGLE_KEEP_EMAIL", "", sentinels={"none"})

    raw_allowed = os.getenv("KEEP_ALLOWED_DIRS", "")
    if _UNINTERPOLATED_VAR_RE.match(raw_allowed.strip()):
        raw_allowed = ""
    keep_allowed_dirs = parse_allowed_dirs(raw_allowed)

    raw_max = _clean_env("KEEP_MAX_NOTE_CHARS", str(DEFAULT_MAX_NOTE_CHARS))
    try:
        parsed_max = int(raw_max)
    except ValueError:
        parsed_max = DEFAULT_MAX_NOTE_CHARS
    keep_max_note_chars = max(100, min(parsed_max, MAX_SAFE_NOTE_CHARS))

    keep_keyring_service = (
        _clean_env("KEEP_KEYRING_SERVICE", DEFAULT_KEYRING_SERVICE)
        or DEFAULT_KEYRING_SERVICE
    )

    raw_takeout = _clean_env("KEEP_TAKEOUT_DIR", "", sentinels={"none"})
    keep_takeout_dir = Path(raw_takeout).expanduser() if raw_takeout else None

    raw_sa_path = _clean_env("KEEP_WORKSPACE_SA_PATH", "")
    keep_workspace_sa_path = (
        Path(raw_sa_path).expanduser()
        if raw_sa_path
        else data_dir / "keep_workspace_service_account.json"
    )

    blogger_default_blog_id = _clean_env("BLOGGER_DEFAULT_BLOG_ID", "")
    blogger_default_blog_url = _normalize_optional_url(
        _clean_env("BLOGGER_DEFAULT_BLOG_URL", "", sentinels=_OPTIONAL_URL_SENTINELS)
    )

    raw_client_secret = _clean_env("BLOGGER_CLIENT_SECRET_PATH", "")
    blogger_client_secret_path = (
        Path(raw_client_secret).expanduser()
        if raw_client_secret
        else data_dir / "blogger_client_secret.json"
    )

    raw_token = _clean_env("BLOGGER_TOKEN_PATH", "")
    blogger_token_path = (
        Path(raw_token).expanduser()
        if raw_token
        else data_dir / "blogger_token.json"
    )

    return PluginConfig(
        data_dir=data_dir,
        keep_backend=keep_backend,
        keep_email=keep_email,
        keep_allowed_dirs=keep_allowed_dirs,
        keep_max_note_chars=keep_max_note_chars,
        keep_keyring_service=keep_keyring_service,
        keep_takeout_dir=keep_takeout_dir,
        keep_workspace_sa_path=keep_workspace_sa_path,
        blogger_default_blog_id=blogger_default_blog_id,
        blogger_default_blog_url=blogger_default_blog_url,
        blogger_client_secret_path=blogger_client_secret_path,
        blogger_token_path=blogger_token_path,
        blog_context_max_results=DEFAULT_CONTEXT_MAX_RESULTS,
    )
