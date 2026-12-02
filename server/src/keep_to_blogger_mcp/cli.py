"""Interactive setup and diagnostics CLI for Keep to Blogger Drafts."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import secrets
import urllib.parse

import gkeepapi
import google_auth_oauthlib.flow
import gpsoauth
import keyring
from googleapiclient.discovery import build

from keep_to_blogger_mcp import __version__
from keep_to_blogger_mcp.blogger_client import SCOPES as BLOGGER_SCOPES
from keep_to_blogger_mcp.blogger_client import BloggerClient
from keep_to_blogger_mcp.config import PluginConfig, load_config
from keep_to_blogger_mcp.keep_backend import create_keep_backend

_OAUTH_COOKIE_RE = re.compile(r"(oauth2_4(?:/|%2[fF])\S+)")
_SECRET_RESULT_KEYS = {"Token", "Auth", "SID", "LSID"}


def _normalize_oauth_token(raw: str) -> str:
    """Clean pasted oauth_token input (handles quotes, URL-encoding, or extra table columns)."""
    cleaned = raw.strip().strip("'\"")
    match = _OAUTH_COOKIE_RE.search(cleaned)
    if match:
        cleaned = match.group(1).strip("'\"")
    if "%2f" in cleaned.lower():
        cleaned = urllib.parse.unquote(cleaned)
    return cleaned.strip()


def _cmd_doctor(config: PluginConfig) -> int:
    try:
        keep_status = create_keep_backend(config).status()
    except ValueError as exc:
        keep_status = {"backend": config.keep_backend, "ready": False, "error": str(exc)}

    payload = {
        "version": __version__,
        "data_dir": str(config.data_dir),
        "allowed_dirs": [str(p) for p in config.keep_allowed_dirs],
        "keep": keep_status,
        "blogger": BloggerClient(config).status(),
    }
    print(json.dumps(payload, indent=2))
    return 0


def _cmd_setup_blogger(config: PluginConfig, no_browser: bool, timeout: int) -> int:
    config_dir = config.blogger_token_path.parent
    config_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(config_dir, 0o700)
    except OSError:
        pass

    if not config.blogger_client_secret_path.exists():
        print("Blogger OAuth client secret JSON not found.", flush=True)
        print(f"Expected path: {config.blogger_client_secret_path}\n", flush=True)
        print("Follow these steps to create a free Google Cloud Desktop OAuth Client ID:", flush=True)
        print("1. Open https://console.cloud.google.com/ and create or select a free project.", flush=True)
        print("2. Go to APIs & Services > Library, search for 'Blogger API', and click Enable.", flush=True)
        print("3. Configure APIs & Services > OAuth consent screen (External / Testing; add your email under Test users).", flush=True)
        print("4. Go to APIs & Services > Credentials > Create Credentials > OAuth client ID.", flush=True)
        print("5. Choose Application type: Desktop app, create it, and download the JSON file.", flush=True)
        print(f"6. Save that file as: {config.blogger_client_secret_path}", flush=True)
        print("7. Re-run: keep-to-blogger-cli setup-blogger", flush=True)
        return 1

    print(f"Starting OAuth 2.0 flow using {config.blogger_client_secret_path}...", flush=True)
    flow = google_auth_oauthlib.flow.InstalledAppFlow.from_client_secrets_file(
        str(config.blogger_client_secret_path),
        BLOGGER_SCOPES,
    )
    creds = flow.run_local_server(
        port=0,
        open_browser=not no_browser,
        timeout_seconds=timeout,
        access_type="offline",
        prompt="consent",
    )

    config.blogger_token_path.parent.mkdir(parents=True, exist_ok=True)
    config.blogger_token_path.write_text(creds.to_json(), encoding="utf-8")
    try:
        os.chmod(config.blogger_token_path, 0o600)
    except OSError:
        pass
    print(f"Saved OAuth refresh token securely to: {config.blogger_token_path}", flush=True)

    service = build("blogger", "v3", credentials=creds, cache_discovery=False)
    response = service.blogs().listByUser(userId="self").execute()
    blogs = response.get("items") or []
    print(f"Verified Blogger API v3 connection! Blogs accessible on account: {len(blogs)}", flush=True)
    for blog in blogs:
        print(
            f"  - {blog.get('name') or '(Untitled)'} | id={blog.get('id')} | url={blog.get('url')}",
            flush=True,
        )
    return 0


def _cmd_setup_keep(config: PluginConfig) -> int:
    prompt_suffix = f" [{config.keep_email}]" if config.keep_email else ""
    email = input(f"Google account email{prompt_suffix}: ").strip() or config.keep_email
    if not email:
        print("Google account email is required.")
        return 1

    print("\nNotice: Personal @gmail.com Google Keep uses unofficial gkeepapi endpoints.")
    print("Choose how to supply your Google Keep Master Token:")
    print("1. Paste an existing Master Token (starts with aas_et/...)")
    print("2. Exchange a short-lived browser oauth_token cookie via gpsoauth (Recommended)")
    choice = input("Select 1 or 2 [2]: ").strip() or "2"

    if choice == "2":
        print("\nHow to get oauth_token (never paste tokens into AI chat):")
        print("  1) Open an Incognito/Private window at https://accounts.google.com/EmbeddedSetup and sign in.")
        print("  2) Click 'I agree', ignore any blank/loading screen, and keep the tab open.")
        print("  3) Open DevTools -> Application -> Cookies -> https://accounts.google.com.")
        print("  4) Copy the 'oauth_token' cookie Value (starts with oauth2_4/...) and paste within 1-2 minutes.\n")
        raw_oauth_token = getpass.getpass("OAuth token (hidden input): ")
        oauth_token = _normalize_oauth_token(raw_oauth_token)
        default_android_id = secrets.token_hex(8)
        android_id = (
            input(f"Android ID (16 hex chars) [{default_android_id}]: ").strip()
            or default_android_id
        )
        if not oauth_token or not android_id:
            print("Both oauth_token and android_id are required.")
            return 1

        starts_with_prefix = oauth_token.startswith("oauth2_4/")
        print(
            f"Token format check: length={len(oauth_token)}, "
            f"starts_with_oauth2_4={starts_with_prefix}"
        )

        result = gpsoauth.exchange_token(email, oauth_token, android_id)
        master_token = result.get("Token", "")
        if not master_token:
            error_msg = result.get("Error") or "unknown_error"
            safe_diag = {
                k: v for k, v in result.items() if k not in _SECRET_RESULT_KEYS
            }
            print(f"Token exchange failed ({error_msg}). Diagnostics: {safe_diag}")
            print("Retry immediately with a fresh Incognito EmbeddedSetup oauth_token cookie.")
            return 1
        print("Successfully exchanged OAuth cookie for Master Token.")
    else:
        master_token = getpass.getpass("Master Token (hidden input): ").strip().strip("'\"")
        if not master_token:
            print("Master Token cannot be empty.")
            return 1

    print(f"Verifying Master Token with gkeepapi for {email}...")
    keep = gkeepapi.Keep()
    keep.authenticate(email, master_token)
    keep.sync()

    keyring.set_password(config.keep_keyring_service, email, master_token)
    print(
        f"Saved Master Token securely in your OS credential store "
        f"(service='{config.keep_keyring_service}', account='{email}')."
    )
    print(f"Verified sync! Total notes in Keep: {len(keep.all())}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="keep-to-blogger-cli",
        description="Setup and diagnostics CLI for the Keep to Blogger Drafts Antigravity plugin.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="Print non-secret diagnostics for Keep and Blogger setup.")

    blogger_p = sub.add_parser(
        "setup-blogger",
        help="Run OAuth 2.0 consent flow for Google Blogger API v3.",
    )
    blogger_p.add_argument(
        "--no-browser",
        action="store_true",
        help="Print the OAuth consent URL instead of opening a system browser automatically.",
    )
    blogger_p.add_argument(
        "--timeout",
        type=int,
        default=300,
        help="Seconds to wait for local OAuth callback (default: 300).",
    )

    sub.add_parser(
        "setup-keep",
        help="Set up personal Google Keep (gkeepapi) Master Token in the OS credential store.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    config = load_config()
    if args.command == "doctor":
        return _cmd_doctor(config)
    if args.command == "setup-blogger":
        return _cmd_setup_blogger(
            config,
            no_browser=bool(args.no_browser),
            timeout=int(args.timeout),
        )
    if args.command == "setup-keep":
        return _cmd_setup_keep(config)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
