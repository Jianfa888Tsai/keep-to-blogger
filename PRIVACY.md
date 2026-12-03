# Privacy Policy — Keep to Blogger Drafts

**Effective Date:** December 2026  
**Project:** `keep-to-blogger` (Independent Community Antigravity Plugin)

## 1. Local-First Execution & Zero Developer Telemetry

- This plugin is a **free, non-commercial open-source project** with no advertising, affiliate links, sponsorships, paid tiers, or data monetisation.
- This plugin runs **100% locally** on your machine as a Model Context Protocol (MCP) stdio subprocess launched by Antigravity.
- There are **no developer-operated backend servers, analytics, crash reporters, or telemetry collectors**. The plugin author never sees your files, notes, credentials, or blog posts.

## 2. Local File Access Controls

- Local file reading (`preview_file_import`, `import_file_to_keep`, `import_folder_to_keep`) is restricted strictly to directories explicitly allowlisted in `KEEP_ALLOWED_DIRS` (defaulting to `~/Documents`), with symlink-escape and path-traversal protection (`..`).
- Only extracted text content you choose to import is sent to your selected Google Keep backend; unsupported binary files (images, audio, video, archives) are rejected locally without uploading.

## 3. Credential Storage

- **Blogger OAuth 2.0 Credentials (`blogger_client_secret.json` & `blogger_token.json`):** Stored locally inside the plugin's persistent `${PLUGIN_DATA}` directory (or `KEEP_TO_BLOGGER_DATA_DIR`, defaulting to `~/.config/keep-to-blogger`) with restrictive `0600` file permissions where supported by your OS.
- **Google Keep `gkeepapi` Master Token (if enabled):** Stored in your operating system's native credential store via Python `keyring` (macOS Keychain, Windows Credential Locker, or Linux Secret Service) — never written to plain-text project files.
- **Google Workspace Keep Service Account (if enabled):** Read locally from the user-supplied JSON file inside `${PLUGIN_DATA}`.
- Credentials are never printed by `doctor_check` or logged to MCP output.

## 4. External Endpoints Contacted

Depending on the features you use, the plugin communicates directly from your machine to Google endpoints only:

- **Google Blogger API v3 (`https://www.googleapis.com/blogger/v3`):** Used with your own Google Cloud OAuth 2.0 credentials (`https://www.googleapis.com/auth/blogger` scope) to list your blogs, resolve blog URLs, inspect existing titles/labels, list drafts, create new **draft-only** posts (`isDraft=True`), and patch existing `DRAFT` posts.
- **Google Keep Backend (your choice):**
  - `gkeepapi`: Connects via unofficial `gkeepapi` / `gpsoauth` libraries directly from your machine to your Google Keep account.
  - `takeout_local`: Performs **no network calls**; reads only local Google Takeout export files from `KEEP_TAKEOUT_DIR`.
  - `workspace_api`: Connects to the official Google Keep API v1 (`https://keep.googleapis.com/v1`) using your Workspace Service Account.

## 5. Revoking Access & Deleting Local Data

You can revoke access at any time by:
1. Revoking the OAuth client in your [Google Account Third-Party Access](https://myaccount.google.com/permissions) settings and Google Cloud Console.
2. Deleting `blogger_token.json` and `blogger_client_secret.json` from `${PLUGIN_DATA}` (or `~/.config/keep-to-blogger`).
3. Removing your Master Token entry from your OS credential store (service `keep-to-blogger-mcp`).
