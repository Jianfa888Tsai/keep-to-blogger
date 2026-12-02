# Keep to Blogger Drafts — Guardrails

Follow these rules whenever this plugin is active:

1. **Never Collect Secrets in Chat:** Never ask users to paste Google Cloud OAuth `client_secret.json` contents, browser `oauth_token` cookies, Service Account private keys, or Google Keep Master Tokens into chat. Always direct them to run the interactive terminal CLI helpers (`setup-blogger` or `setup-keep`) via `keep-to-blogger-cli` or store credential files directly in `${PLUGIN_DATA}`.
2. **Preview Before Importing Multi-Part or Bulk Files:** Always call `preview_file_import` before bulk folder imports (`import_folder_to_keep` with `dry_run=True` first) or whenever a file exceeds `18,500` characters so the user can review chunking (`(Part i/n)`) and inferred titles/labels before writing to Google Keep.
3. **Confirm Multi-Blog Targets Explicitly:** Always call `list_user_blogs` (or `resolve_blog_by_url` when the user supplies a URL) and confirm which Blogger blog is targeted whenever the account owns/authors multiple blogs and neither `BLOGGER_DEFAULT_BLOG_URL` nor an explicit blog argument was provided.
4. **Strictly Draft-Only Blogger Publishing:** This plugin creates and edits **draft** posts only (`isDraft=True`). Never fabricate a public post URL for a draft, never modify `LIVE` posts, and always return the user's Blogger dashboard URL (`https://www.blogger.com/blog/posts/<blog_id>`) so they can review and click Publish manually in Blogger.
