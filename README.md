# Keep to Blogger Drafts (`keep-to-blogger`)

> **Disclaimer:** **Keep to Blogger Drafts** is a free, non-commercial, independent open-source community plugin for Google Antigravity. It is **not affiliated with, sponsored by, or endorsed by Google or Alphabet**.

Import local Markdown notes, plain text, documents, PDFs, HTML files, spreadsheets, and emails into **Google Keep**, and transform your Google Keep notes into **private draft blog posts** (`isDraft=True`) on **any Blogger.com or custom-domain Blogger blog** you own or author.

---

## Key Features

- **Multi-Format Local File Ingestion -> Google Keep:**
  - Parses Markdown (`.md`, `.markdown`), plain text (`.txt`, `.rst`, `.org`, `.log`), Word (`.docx`), OpenDocument (`.odt`), Rich Text (`.rtf`), EPUB (`.epub`), PowerPoint (`.pptx`), Excel (`.xlsx`), PDFs (`.pdf`), HTML/XML (`.html`, `.htm`, `.xml`), email files (`.eml`), and structured data (`.csv`, `.tsv`, `.json`, `.yaml`, `.yml`, `.toml`).
  - Extracts YAML frontmatter (`title`, `tags`, `labels`) and first H1 headings, converts Markdown checkboxes into native Google Keep checklists, and automatically splits long documents into clean `(Part i/n)` chunks under Google Keep's 20,000-character limit.
  - Enforces directory allowlisting (`KEEP_ALLOWED_DIRS`) with symlink-escape protection.
- **Pluggable Google Keep Backends:**
  - `gkeepapi` *(default)*: Full personal `@gmail.com` read/write using your OS credential store via `keyring`.
  - `takeout_local`: 100% official, zero-ToS-risk **read-only** mode reading your local Google Takeout Keep export folder.
  - `workspace_api`: Official Google Keep API v1 (`keep.googleapis.com`) for Google Workspace Enterprise accounts with Domain-Wide Delegation.
- **Any User-Defined Blogger.com Blog (Multi-Blog Discovery):**
  - Automatically discovers all Blogger blogs on your Google account (`list_user_blogs` -> `blogs.listByUser(userId="self")`).
  - Resolves any `*.blogspot.com` URL or custom domain (`resolve_blog_by_url` -> `blogs.getByUrl`), with optional `BLOGGER_DEFAULT_BLOG_URL` and per-post overrides.
  - Inspects existing live post titles and labels via the authenticated API (works on both public and private blogs).
- **Strictly Draft-Only Safety:**
  - `create_blogger_draft` always sets `isDraft=True`.
  - `update_blogger_draft` refuses to modify any `LIVE` or `SCHEDULED` post.
  - No public-publishing tool is exposed — you always review and publish manually from your Blogger dashboard (`https://www.blogger.com/blog/posts/<blog_id>`).
- **Theme-Neutral Semantic HTML:**
  - Generates clean semantic HTML (`clean_semantic` default) so your own Blogger theme controls typography, with an optional `styled_responsive` preset.

---

## Prerequisites

1. **Python 3.12+**
2. **`uv` package manager** ([astral.sh/uv](https://docs.astral.sh/uv/getting-started/installation/)):
   - macOS / Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
   - Windows PowerShell: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
3. **Antigravity CLI (`agy`)** *(for CLI install/validation)*:
   - macOS / Linux: `curl -fsSL https://antigravity.google/cli/install.sh | bash`
   - Windows PowerShell: `irm https://antigravity.google/cli/install.ps1 | iex`

---

## Installation

### From GitHub (Community Distribution)
```bash
agy plugin install https://github.com/crispvane-labs/keep-to-blogger
```

### From a Local Clone
Ensure no local `server/.venv` symlink exists inside the plugin directory (because `agy plugin install` rejects symlinks pointing outside the plugin root), then install:
```bash
rm -rf ./keep-to-blogger/server/.venv
agy plugin install ./keep-to-blogger
```

Verify installation:
```bash
agy plugin list
```

---

## Configuration Variables

Antigravity prompts for these optional plugin variables under **Customizations > Installed** (or when enabling via `agy plugin enable keep-to-blogger`):

| Variable | Default | Description |
| :--- | :--- | :--- |
| `KEEP_BACKEND` | `gkeepapi` | Google Keep mode: `gkeepapi`, `takeout_local`, or `workspace_api`. |
| `GOOGLE_KEEP_EMAIL` | *(empty)* | Google account email for `gkeepapi` or `workspace_api` delegation. |
| `KEEP_TAKEOUT_DIR` | *(empty)* | Path to your extracted Google Takeout `Keep` folder (`takeout_local` mode). |
| `KEEP_ALLOWED_DIRS` | `~/Documents` | Allowlisted local folders for file imports (`:` separated on macOS/Linux, `;` on Windows, or JSON array). |
| `BLOGGER_DEFAULT_BLOG_URL` | *(empty)* | Optional default Blogger URL (`https://myblog.blogspot.com` or custom domain). |

---

## One-Time Authentication Setup (Run in Your Terminal)

> **Security Note:** Never paste OAuth secrets, JSON credentials, cookies, or Master Tokens into AI chat. Always run the interactive terminal setup helpers below.

Find your installed plugin root (for example `~/.gemini/config/plugins/keep-to-blogger`, or your cloned directory) and run:

### 1. Set Up Official Blogger API v3 (Desktop OAuth 2.0)

1. Open [Google Cloud Console](https://console.cloud.google.com/) and create or select a free project.
2. Go to **APIs & Services > Library**, search for **Blogger API**, and click **Enable**.
3. Go to **APIs & Services > OAuth consent screen**, choose **External** (Testing status is fine for personal use), and add your Google account email under **Test users**.
4. Go to **APIs & Services > Credentials > Create Credentials > OAuth client ID**, choose **Desktop app**, and download the JSON file.
5. Save that file as `blogger_client_secret.json` inside your plugin data directory (run `doctor_check` in chat or `keep-to-blogger-cli doctor` in terminal to see the exact `data_dir` path, e.g. `~/.config/keep-to-blogger` when run standalone or `${PLUGIN_DATA}` inside Antigravity).
6. Run the OAuth consent helper in Terminal:
   ```bash
   uv run --directory /path/to/keep-to-blogger/server keep-to-blogger-cli setup-blogger
   ```
   Sign in via your browser. The helper stores `blogger_token.json` locally (`0600`) and prints all Blogger blogs found on your account.

### 2. Set Up Your Chosen Google Keep Backend

#### Option A: `gkeepapi` (Personal `@gmail.com` Read & Write)
> **Important Notice:** Google does not provide an official consumer Google Keep API. `gkeepapi` uses reverse-engineered mobile endpoints via `gpsoauth`. Use at your own discretion; Google security checks may occasionally require refreshing your Master Token.

Run in Terminal:
```bash
uv run --directory /path/to/keep-to-blogger/server keep-to-blogger-cli setup-keep
```
Follow the prompts to exchange a short-lived `oauth_token` cookie (or paste an existing `aas_et/...` Master Token). Your Master Token is saved securely in your OS credential store (macOS Keychain, Windows Credential Locker, or Linux Secret Service).

#### Option B: `takeout_local` (100% Official Consumer Export — Read-Only)
1. Export your Keep notes from [Google Takeout](https://takeout.google.com/) (select **Keep** only).
2. Extract the archive and set `KEEP_BACKEND=takeout_local` and `KEEP_TAKEOUT_DIR=/path/to/Takeout/Keep`.
3. Note: `takeout_local` supports listing/reading notes for Blogger drafting, while writing new notes back into Keep requires `gkeepapi` or `workspace_api`.

#### Option C: `workspace_api` (Official Google Workspace Keep API v1)
1. Enable the **Google Keep API** in a Google Cloud project linked to your Google Workspace domain.
2. Authorize a Service Account with Domain-Wide Delegation for scope `https://www.googleapis.com/auth/keep`.
3. Save the Service Account JSON as `keep_workspace_service_account.json` in `data_dir`, set `KEEP_BACKEND=workspace_api`, and set `GOOGLE_KEEP_EMAIL` to the Workspace user email to impersonate.

---

## Supported Local File Formats

| Category | Extensions | Notes |
| :--- | :--- | :--- |
| Markdown & Text | `.md`, `.markdown`, `.txt`, `.rst`, `.org`, `.log` | Supports YAML frontmatter (`title`, `tags`, `labels`), checklists (`- [ ]`), `clean_text` or `raw_markdown` modes |
| Documents | `.docx`, `.odt`, `.rtf`, `.epub`, `.pptx`, `.xlsx` | Extracts paragraph, slide, and tabular text |
| PDFs | `.pdf` | Extracts embedded text via `pypdf` (warns if scanned image PDF needs OCR) |
| Web & Email | `.html`, `.htm`, `.xml`, `.eml` | Extracts title and clean readable text |
| Structured Data | `.csv`, `.tsv`, `.json`, `.yaml`, `.yml`, `.toml` | Formats rows or keys into readable note text |
| Binary Media | `.png`, `.jpg`, `.mp3`, `.mp4`, `.zip`, etc. | Rejected with guidance (neither Keep API nor Blogger API v3 supports raw binary file uploads directly; host externally or link via Google Drive) |

---

## Available MCP Tools (`keep_to_blogger`)

- **Diagnostics:** `doctor_check`
- **Files -> Google Keep:** `preview_file_import`, `import_file_to_keep`, `import_folder_to_keep` (`dry_run=True` default), `create_keep_note`
- **Google Keep Retrieval:** `list_keep_notes`, `get_keep_note`, `tag_keep_note_drafted`
- **User-Defined Blogger Drafts:** `list_user_blogs`, `resolve_blog_by_url`, `get_blog_context`, `preview_blogger_draft_html`, `create_blogger_draft`, `list_blogger_drafts`, `update_blogger_draft`

---

## License

MIT License — see [LICENSE](LICENSE) and [PRIVACY.md](PRIVACY.md).
