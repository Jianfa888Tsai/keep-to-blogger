"""Path allowlist and symlink-escape protection for local file and folder imports."""

from __future__ import annotations

from pathlib import Path


def _resolve_within_allowlist(raw_path: str, allowed_dirs: list[Path]) -> Path:
    raw = raw_path.strip()
    if not raw:
        raise ValueError("Path must not be empty.")

    candidate = Path(raw).expanduser().resolve(strict=False)
    resolved_roots = [root.expanduser().resolve(strict=False) for root in allowed_dirs]

    if not any(candidate.is_relative_to(root) for root in resolved_roots):
        allowed_display = ", ".join(str(root) for root in resolved_roots)
        raise PermissionError(
            f"Access denied: '{candidate}' is outside KEEP_ALLOWED_DIRS ({allowed_display})."
        )
    return candidate


def validate_allowed_path(file_path: str, allowed_dirs: list[Path]) -> Path:
    """Resolve a file path and ensure it resides strictly inside allowlisted directories."""
    candidate = _resolve_within_allowlist(file_path, allowed_dirs)
    if not candidate.exists():
        raise FileNotFoundError(f"File not found: '{candidate}'.")
    if not candidate.is_file():
        raise ValueError(f"Path is not a regular file: '{candidate}'.")
    return candidate


def validate_allowed_dir(dir_path: str, allowed_dirs: list[Path]) -> Path:
    """Resolve a directory path and ensure it resides strictly inside allowlisted directories."""
    candidate = _resolve_within_allowlist(dir_path, allowed_dirs)
    if not candidate.exists():
        raise FileNotFoundError(f"Directory not found: '{candidate}'.")
    if not candidate.is_dir():
        raise ValueError(f"Path is not a directory: '{candidate}'.")
    return candidate
