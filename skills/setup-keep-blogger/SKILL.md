---
name: setup-keep-blogger
description: >-
  Guides interactive setup and diagnostics for Keep to Blogger Drafts: checks
  that uv is installed, inspects readiness with doctor_check, configures the
  user's Blogger API v3 OAuth credentials, and helps choose and configure a
  Google Keep backend (gkeepapi, takeout_local, or workspace_api).
---

# Setup: Keep to Blogger Drafts

Use this workflow when a user asks to check setup status, install prerequisites, or connect their Google Keep and Blogger.com accounts.

## 1. Check `uv` Prerequisite

The bundled MCP server runs via `uv`. Ensure `uv` is available on the user's machine:

1. Check `uv --version` (or `"$HOME/.local/bin/uv" --version` on macOS/Linux; `& "$HOME\.local\bin\uv.exe" --version` on Windows PowerShell).
2. If `uv` is missing, explain that `uv` manages an isolated Python environment for the MCP server and guide/install it:
   - **macOS / Linux:** `curl -LsSf https://astral.sh/uv/install.sh | sh` then `export PATH="$HOME/.local/bin:$PATH" && uv --version`
   - **Windows (PowerShell):** `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"` then `$env:PATH = "$HOME\.local\bin;" + $env:PATH; uv --version`

## 2. Run Diagnostics First

Call `doctor_check` on the `keep_to_blogger` MCP server to inspect (without exposing any secrets):
- `data_dir` path (where credential files live),
- `keep_backend` mode (`gkeepapi`, `takeout_local`, or `workspace_api`) and readiness,
- `blogger` OAuth token readiness and configured default blog,
- `allowed_dirs` currently permitted for local file imports.

Report the non-secret diagnostic results clearly to the user.

## 3. Configure Official Blogger API v3 (User's Own Blog)

If `blogger` is not yet authorized:

1. Guide the user to create a free Desktop OAuth 2.0 Client ID in [Google Cloud Console](https://console.cloud.google.com/):
   - Enable **Blogger API** under **APIs & Services > Library**.
   - Configure **OAuth consent screen** (External / Testing, add their Google email under **Test users**).
   - Create **OAuth client ID** (type **Desktop app**), download the JSON file, and save it as `<data_dir>/blogger_client_secret.json` (using the exact `data_dir` reported by `doctor_check`).
2. Direct the user to run the interactive OAuth setup in their Terminal (never paste secrets in chat):
   ```bash
   uv run --directory "$PLUGIN_ROOT/server" keep-to-blogger-cli setup-blogger
   ```
   *(If `PLUGIN_ROOT` is not set in their shell, replace `$PLUGIN_ROOT` with the plugin install directory reported by `doctor_check` or `~/.gemini/config/plugins/keep-to-blogger`.)*
3. Once completed, call `list_user_blogs` to verify live access and display all Blogger blogs available on their account (`blog_id`, `name`, `url`).

## 4. Configure Google Keep Backend

Help the user set up whichever backend matches their needs:

- **`gkeepapi` (Personal `@gmail.com` Read/Write):**
  - Remind the user that Google has no official consumer Keep API, so `gkeepapi` uses unofficial endpoints.
  - Ensure `GOOGLE_KEEP_EMAIL` is set in plugin configuration variables, then direct them to run in Terminal:
    ```bash
    uv run --directory "$PLUGIN_ROOT/server" keep-to-blogger-cli setup-keep
    ```
  - This stores their Master Token safely in their OS credential store (`keyring`) and verifies `keep.sync()`.
- **`takeout_local` (Official Consumer Read-Only Export):**
  - Export Keep notes from [Google Takeout](https://takeout.google.com/), unzip locally, and set `KEEP_BACKEND=takeout_local` plus `KEEP_TAKEOUT_DIR` to the extracted `Keep` folder.
- **`workspace_api` (Official Google Workspace Keep API v1):**
  - Place a Domain-Wide Delegation Service Account JSON at `<data_dir>/keep_workspace_service_account.json`, set `KEEP_BACKEND=workspace_api`, and set `GOOGLE_KEEP_EMAIL` to the delegated Workspace user email.
