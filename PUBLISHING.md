# Public Open-Source Release Guide

This checklist covers free, non-commercial open-source distribution via GitHub (plus optional PyPI packaging) and notes upstream Google API compliance boundaries.

---

## Public Distribution via GitHub (+ Optional PyPI)

### 0. Ensure Antigravity CLI (`agy`) Is Installed
- macOS / Linux: `curl -fsSL https://antigravity.google/cli/install.sh | bash`
- Windows PowerShell: `irm https://antigravity.google/cli/install.ps1 | iex`

### 1. Run Automated Tests Locally (Using an External Virtualenv)
Use `UV_PROJECT_ENVIRONMENT` outside `keep-to-blogger/` so `uv` does not leave a `.venv` symlink inside the plugin folder (`agy plugin install` rejects symlinks pointing outside the plugin root):
```bash
cd keep-to-blogger/server
rm -rf .venv
UV_PROJECT_ENVIRONMENT=/tmp/keep-to-blogger-venv uv sync
UV_PROJECT_ENVIRONMENT=/tmp/keep-to-blogger-venv uv run pytest -v
```
Verify **100% of unit, integration, and privacy-scan tests pass**.

### 2. Validate Plugin Bundle Strictly
From the parent directory containing `keep-to-blogger/`:
```bash
agy plugin validate --strict ./keep-to-blogger
agy plugin install ./keep-to-blogger
agy plugin list
```
Confirm `agy plugin validate --strict` finishes with **0 errors and 0 warnings**.

### 3. Verify Zero Secrets or Personal Data
Confirm no `.env`, `*client_secret*.json`, `*token*.json`, or personal emails/domains/blog IDs exist anywhere inside `keep-to-blogger/` (the test suite also includes an automated scan in `tests/test_server_mcp.py`).

### 4. Publish to a Public GitHub Repository
1. Public repository: `https://github.com/crispvane-labs/keep-to-blogger`
2. `plugin.json` is configured with `"homepage"` and `"repository"` pointing to `https://github.com/crispvane-labs/keep-to-blogger`, and `README.md` uses `crispvane-labs`.
3. Re-run `agy plugin validate --strict ./keep-to-blogger`.
4. Commit, tag a release (`git tag v1.0.1 && git push origin main --tags`), and add GitHub repository topics for discoverability:
   - `antigravity-plugin`
   - `agy-plugin`
   - `mcp-server`
   - `google-keep`
   - `blogger`
5. Other users can immediately install your plugin via:
   ```bash
   agy plugin install https://github.com/crispvane-labs/keep-to-blogger
   ```

### 5. Optional: Publish the Python Server to PyPI for Faster `uvx` Installs
Publishing `keep-to-blogger-mcp` to PyPI lets users run a pinned wheel without compiling/syncing the local source tree:
```bash
cd keep-to-blogger/server
uv build
uv publish
```
Once `keep-to-blogger-mcp==1.0.1` is live on PyPI, update `mcp_config.json` from `uv run --directory "${PLUGIN_ROOT}/server"` to pinned `uvx`:
```json
{
  "mcpServers": {
    "keep_to_blogger": {
      "command": "uvx",
      "args": [
        "keep-to-blogger-mcp==1.0.1"
      ],
      ...
    }
  }
}
```
Remember to re-run `agy plugin validate --strict ./keep-to-blogger` before tagging the updated release.

---

## Upstream API & Non-Commercial Scope Note

- **Local User-Owned Credentials Only:** This project is designed strictly for local, user-owned execution (`stdio` MCP server). Users supply their own Google Cloud Desktop OAuth credentials (`blogger_client_secret.json`) and local tokens; no centralised developer server or hosted OAuth app is operated.
- **Official vs. Unofficial Keep Backends:** `takeout_local` (official Google Takeout export, read-only) and `workspace_api` (official Google Keep API v1 for Google Workspace) use official Google interfaces. `gkeepapi` uses unofficial consumer endpoints for personal convenience and is provided strictly as a free, optional open-source adapter.
