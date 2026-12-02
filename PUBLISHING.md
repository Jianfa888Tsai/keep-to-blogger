# Public Release & Marketplace Publishing Guide

This checklist covers **Path A (Immediate Public Distribution via GitHub + optional PyPI)** and notes the policy boundary for **Path B (Official Antigravity Marketplace)**.

---

## Path A: Immediate Public Distribution via GitHub (+ Optional PyPI)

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
1. Public repository: `https://github.com/Jianfa888Tsai/keep-to-blogger`
2. `plugin.json` is configured with `"homepage"` and `"repository"` pointing to `https://github.com/Jianfa888Tsai/keep-to-blogger`, and `README.md` uses `Jianfa888Tsai`.
3. Re-run `agy plugin validate --strict ./keep-to-blogger`.
4. Commit, tag a release (`git tag v1.0.0 && git push origin main --tags`), and add GitHub repository topics for discoverability:
   - `antigravity-plugin`
   - `agy-plugin`
   - `mcp-server`
   - `google-keep`
   - `blogger`
5. Other users can immediately install your plugin via:
   ```bash
   agy plugin install https://github.com/Jianfa888Tsai/keep-to-blogger
   ```

### 5. Optional: Publish the Python Server to PyPI for Faster `uvx` Installs
Publishing `keep-to-blogger-mcp` to PyPI lets users run a pinned wheel without compiling/syncing the local source tree:
```bash
cd keep-to-blogger/server
uv build
uv publish
```
Once `keep-to-blogger-mcp==1.0.0` is live on PyPI, update `mcp_config.json` from `uv run --directory "${PLUGIN_ROOT}/server"` to pinned `uvx`:
```json
{
  "mcpServers": {
    "keep_to_blogger": {
      "command": "uvx",
      "args": [
        "keep-to-blogger-mcp==1.0.0"
      ],
      ...
    }
  }
}
```
Remember to re-run `agy plugin validate --strict ./keep-to-blogger` before tagging the updated release.

---

## Path B: Official Antigravity Marketplace (`antigravity-plugins-partners`) Note

Google's curated Antigravity Marketplace requires strict API and security review:
- **Keep API Compliance:** The `gkeepapi` / `gpsoauth` backend uses unofficial reverse-engineered Google endpoints and browser cookie exchange. Because of that, submit an **official-API-only edition** (local file parsers + `takeout_local` + `workspace_api` + official Blogger API v3) if applying for the curated `antigravity-plugins-partners` catalog, while keeping the full `gkeepapi` community edition on GitHub.
- **OAuth Verification (if offering 1-click centralized OAuth):** Hosting a centralized OAuth app for `https://www.googleapis.com/auth/blogger` requires completing Google Cloud's **Sensitive Scope Verification** (verified domain, live Privacy Policy & Terms of Service, and OAuth consent demo video).
- **Submission Form:** Check the latest partner intake requirements at `https://antigravity.google/docs/plugins` and `https://antigravity.google/docs/marketplace`.
