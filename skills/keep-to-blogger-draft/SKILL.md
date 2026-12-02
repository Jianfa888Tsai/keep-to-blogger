---
name: keep-to-blogger-draft
description: >-
  Turns Google Keep notes (from gkeepapi, Google Takeout exports, or Workspace
  Keep API) into private, unpublished draft posts on any user-defined
  Blogger.com or custom-domain blog using official Blogger API v3.
---

# Turn Google Keep Notes into a Blogger Draft Post

Use this workflow when the user wants to convert one or more Google Keep notes into a draft blog post on their Blogger blog.

## Step-by-Step Workflow

1. **Locate & Read Source Keep Note(s):**
   - Call `list_keep_notes` (by `query`, `label`, or `limit`) to find candidate notes, then call `get_keep_note(note_id=...)` on each selected note to read its full body, checklist items, and labels.
   - Check `attachment_count`: if the note contains embedded images or drawings in Keep, remind the user that Blogger API v3 cannot upload Keep image binaries directly, so images need publicly hosted `https://` URLs if they want them inside the post.
2. **Resolve & Confirm Target Blogger Blog:**
   - If the user gave a blog URL (either `*.blogspot.com` or a custom domain), call `resolve_blog_by_url(blog_url=...)`.
   - Otherwise, call `list_user_blogs()` to inspect all blogs on the authenticated Blogger account.
   - If the user has multiple blogs and did not specify one (and no default blog is configured), show the list of blogs and confirm which blog should receive the draft.
3. **Review Existing Blog Context:**
   - Call `get_blog_context(blog_id=...)` to inspect recent published titles and existing labels on that target blog so the draft title avoids duplicates and labels align with the user's existing taxonomy (reuse relevant Keep labels where appropriate).
4. **Format & Preview Draft HTML:**
   - Draft clear, engaging Markdown or HTML from the Keep note(s) and suggest a fitting title and labels.
   - Call `preview_blogger_draft_html(content=..., input_format="markdown", style_preset="clean_semantic")` (or `style_preset="styled_responsive"` only if the user prefers inline responsive styling over their Blogger theme's CSS).
   - Fix any `validation.errors` (for example, local `file://` image references) before creating the draft.
5. **Create Private Draft & Optionally Tag Keep Note:**
   - Call `create_blogger_draft(title=..., content=..., labels=..., input_format="markdown", blog_id=...)` (always creates with `isDraft=True`).
   - Verify creation by calling `list_blogger_drafts(blog_id=..., max_results=5)` and confirming the new `post_id` appears with `status="DRAFT"`.
   - Optionally (when using a writable Keep backend like `gkeepapi`), offer or call `tag_keep_note_drafted` to tag the source Keep note as `blogger-draft` with the Blogger dashboard reference.
   - Present the `post_id`, `title`, `labels`, `status` (`DRAFT`), and the direct Blogger dashboard link (`https://www.blogger.com/blog/posts/<blog_id>`) so the user can review and publish manually.
