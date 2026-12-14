"""Official Google Blogger API v3 client (user-defined multi-blog, strictly draft-only)."""

from __future__ import annotations

import logging
import os
from collections import Counter
from typing import Any
from urllib.parse import urlparse

import google.auth.transport.requests
import google.oauth2.credentials
from googleapiclient.discovery import build

from keep_to_blogger_mcp.config import PluginConfig

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/blogger"]


class BloggerAuthError(RuntimeError):
    """Raised when Blogger OAuth credentials are missing, expired, or invalid."""


class BlogSelectionRequiredError(ValueError):
    """Raised when no target blog is selected and the user has zero or multiple blogs."""

    def __init__(self, message: str, blogs: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.blogs = blogs or []


class DraftOnlyViolationError(PermissionError):
    """Raised if an operation attempts to modify a non-DRAFT post."""


def dashboard_url_for_blog(blog_id: str) -> str:
    """Return the user's Blogger dashboard post-management URL for manual review/publishing."""
    return f"https://www.blogger.com/blog/posts/{blog_id}"


def _normalize_blog_url(raw_url: str) -> str:
    cleaned = raw_url.strip()
    if not cleaned:
        raise ValueError("blog_url must not be empty.")
    if "://" not in cleaned:
        cleaned = f"https://{cleaned}"
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"Invalid Blogger URL '{raw_url}'. Provide a valid http(s):// blog URL.")
    return cleaned


def _simplify_blog(blog: dict[str, Any]) -> dict[str, Any]:
    posts_meta = blog.get("posts") or {}
    blog_id = str(blog.get("id", ""))
    return {
        "blog_id": blog_id,
        "name": str(blog.get("name", "")),
        "url": str(blog.get("url", "")),
        "posts_total": int(posts_meta.get("totalItems", 0) or 0),
        "status": str(blog.get("status", "LIVE")),
        "dashboard_url": dashboard_url_for_blog(blog_id) if blog_id else "",
    }


def _simplify_post(post: dict[str, Any], include_content: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {
        "post_id": str(post.get("id", "")),
        "title": str(post.get("title", "")),
        "status": str(post.get("status", "")),
        "url": str(post.get("url", "")),
        "published": str(post.get("published", "")),
        "updated": str(post.get("updated", "")),
        "labels": post.get("labels") or [],
    }
    if include_content:
        result["content"] = str(post.get("content", ""))
    return result


class BloggerClient:
    """User-agnostic, draft-only wrapper around Google Blogger API v3."""

    def __init__(self, config: PluginConfig, service: Any | None = None) -> None:
        self.config = config
        self._service = service
        self._url_cache: dict[str, dict[str, Any]] = {}
        self._id_cache: dict[str, dict[str, Any]] = {}

    def status(self) -> dict[str, Any]:
        secret_exists = self.config.blogger_client_secret_path.exists()
        token_exists = self.config.blogger_token_path.exists()
        return {
            "client_secret_path": str(self.config.blogger_client_secret_path),
            "client_secret_found": secret_exists,
            "token_path": str(self.config.blogger_token_path),
            "token_found": token_exists,
            "default_blog_id": self.config.blogger_default_blog_id,
            "default_blog_url": self.config.blogger_default_blog_url,
            "ready": token_exists,
            "draft_only": True,
            "setup_hint": (
                None
                if token_exists
                else "Save your OAuth Desktop JSON as blogger_client_secret.json and run 'keep-to-blogger-cli setup-blogger' in Terminal."
            ),
        }

    def _get_service(self) -> Any:
        if self._service is not None:
            return self._service

        token_path = self.config.blogger_token_path
        if not token_path.exists():
            raise BloggerAuthError(
                f"Blogger OAuth token not found at '{token_path}'. "
                "Run 'keep-to-blogger-cli setup-blogger' in Terminal first."
            )

        creds = google.oauth2.credentials.Credentials.from_authorized_user_file(
            str(token_path), SCOPES
        )
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                logger.info("Refreshing expired Blogger OAuth access token.")
                creds.refresh(google.auth.transport.requests.Request())
                token_path.parent.mkdir(parents=True, exist_ok=True)
                token_path.write_text(creds.to_json(), encoding="utf-8")
                try:
                    os.chmod(token_path, 0o600)
                except OSError:
                    pass
            else:
                raise BloggerAuthError(
                    f"Blogger OAuth token at '{token_path}' is invalid and cannot be refreshed. "
                    "Re-run 'keep-to-blogger-cli setup-blogger' in Terminal."
                )

        self._service = build("blogger", "v3", credentials=creds, cache_discovery=False)
        return self._service

    def list_user_blogs(self) -> list[dict[str, Any]]:
        """List all Blogger blogs owned or authored by the authenticated Google account."""
        service = self._get_service()
        response = service.blogs().listByUser(userId="self").execute()
        blogs = [_simplify_blog(item) for item in (response.get("items") or [])]
        for blog in blogs:
            if blog["blog_id"]:
                self._id_cache[blog["blog_id"]] = blog
            if blog["url"]:
                self._url_cache[blog["url"].rstrip("/").lower()] = blog
        return blogs

    def resolve_blog_by_url(self, blog_url: str) -> dict[str, Any]:
        """Resolve any Blogger.com (*.blogspot.com) or custom-domain blog URL to its metadata."""
        normalized = _normalize_blog_url(blog_url)
        cache_key = normalized.rstrip("/").lower()
        if cache_key in self._url_cache:
            return self._url_cache[cache_key]

        service = self._get_service()
        raw_blog = service.blogs().getByUrl(url=normalized).execute()
        simplified = _simplify_blog(raw_blog)
        self._url_cache[cache_key] = simplified
        if simplified["blog_id"]:
            self._id_cache[simplified["blog_id"]] = simplified
        return simplified

    def _get_blog_by_id(self, blog_id: str) -> dict[str, Any]:
        clean_id = blog_id.strip()
        if not clean_id:
            raise ValueError("blog_id must not be empty.")
        if clean_id in self._id_cache:
            return self._id_cache[clean_id]

        service = self._get_service()
        raw_blog = service.blogs().get(blogId=clean_id).execute()
        simplified = _simplify_blog(raw_blog)
        self._id_cache[clean_id] = simplified
        return simplified

    def resolve_target_blog(
        self,
        blog_id: str | None = None,
        blog_url: str | None = None,
    ) -> dict[str, Any]:
        """Resolve target Blogger blog using explicit args -> config defaults -> account discovery."""
        if blog_id and blog_id.strip():
            return self._get_blog_by_id(blog_id.strip())
        if blog_url and blog_url.strip():
            return self.resolve_blog_by_url(blog_url.strip())
        if self.config.blogger_default_blog_id:
            return self._get_blog_by_id(self.config.blogger_default_blog_id)
        if self.config.blogger_default_blog_url:
            return self.resolve_blog_by_url(self.config.blogger_default_blog_url)

        blogs = self.list_user_blogs()
        if len(blogs) == 1:
            return blogs[0]
        if len(blogs) > 1:
            summary = "; ".join(
                f"{b['name'] or '(untitled)'} (id={b['blog_id']}, url={b['url']})"
                for b in blogs
            )
            raise BlogSelectionRequiredError(
                f"Multiple Blogger blogs found on your account ({len(blogs)}): {summary}. "
                "Specify blog_id or blog_url (or set BLOGGER_DEFAULT_BLOG_URL).",
                blogs=blogs,
            )
        raise BlogSelectionRequiredError(
            "No Blogger blogs found on the authenticated Google account. "
            "Create a blog at https://www.blogger.com/ or pass a blog_url where you have author access.",
            blogs=[],
        )

    def get_blog_context(
        self,
        blog_id: str | None = None,
        blog_url: str | None = None,
        max_results: int = 100,
    ) -> dict[str, Any]:
        """Fetch existing live post titles and label taxonomy via authenticated API (works for private blogs too)."""
        target = self.resolve_target_blog(blog_id=blog_id, blog_url=blog_url)
        clamped_max = max(1, min(int(max_results), 500))
        service = self._get_service()

        response = (
            service.posts()
            .list(
                blogId=target["blog_id"],
                status="LIVE",
                maxResults=clamped_max,
                fetchBodies=False,
            )
            .execute()
        )
        items = response.get("items") or []

        posts: list[dict[str, Any]] = []
        titles: list[str] = []
        label_counter: Counter[str] = Counter()

        for item in items:
            simplified = _simplify_post(item, include_content=False)
            posts.append(simplified)
            if simplified["title"]:
                titles.append(simplified["title"])
            seen_per_post: set[str] = set()
            for lbl in simplified["labels"]:
                clean_lbl = str(lbl).strip()
                if clean_lbl and clean_lbl not in seen_per_post:
                    seen_per_post.add(clean_lbl)
                    label_counter[clean_lbl] += 1

        sorted_label_counts = dict(
            sorted(label_counter.items(), key=lambda pair: (-pair[1], pair[0].lower()))
        )
        existing_labels = sorted(label_counter.keys(), key=lambda s: s.lower())

        return {
            "blog_id": target["blog_id"],
            "blog_name": target["name"],
            "blog_url": target["url"],
            "dashboard_url": target["dashboard_url"],
            "post_count": len(posts),
            "titles": titles,
            "existing_labels": existing_labels,
            "label_counts": sorted_label_counts,
            "posts": posts,
        }

    def list_drafts(
        self,
        blog_id: str | None = None,
        blog_url: str | None = None,
        max_results: int = 20,
        fetch_bodies: bool = False,
    ) -> dict[str, Any]:
        """List DRAFT posts on the user-defined target Blogger blog."""
        target = self.resolve_target_blog(blog_id=blog_id, blog_url=blog_url)
        clamped_max = max(1, min(int(max_results), 500))
        service = self._get_service()

        response = (
            service.posts()
            .list(
                blogId=target["blog_id"],
                status="DRAFT",
                maxResults=clamped_max,
                fetchBodies=fetch_bodies,
            )
            .execute()
        )
        items = response.get("items") or []
        posts = [_simplify_post(item, include_content=fetch_bodies) for item in items]
        return {
            "blog_id": target["blog_id"],
            "blog_name": target["name"],
            "blog_url": target["url"],
            "dashboard_url": target["dashboard_url"],
            "status_filter": "DRAFT",
            "count": len(posts),
            "posts": posts,
        }

    def create_draft(
        self,
        title: str,
        html_content: str,
        labels: list[str] | None = None,
        blog_id: str | None = None,
        blog_url: str | None = None,
    ) -> dict[str, Any]:
        """Create a new private Blogger DRAFT post (strictly enforces isDraft=True)."""
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("title must not be empty.")
        if not html_content.strip():
            raise ValueError("html_content must not be empty.")

        target = self.resolve_target_blog(blog_id=blog_id, blog_url=blog_url)
        clean_labels = [lbl.strip() for lbl in (labels or []) if lbl and lbl.strip()]
        body: dict[str, Any] = {
            "kind": "blogger#post",
            "title": clean_title,
            "content": html_content,
            "labels": clean_labels,
        }

        service = self._get_service()
        created = (
            service.posts()
            .insert(blogId=target["blog_id"], body=body, isDraft=True)
            .execute()
        )
        result = _simplify_post(created, include_content=False)
        result["blog_id"] = target["blog_id"]
        result["blog_name"] = target["name"]
        result["blog_url"] = target["url"]
        result["dashboard_url"] = target["dashboard_url"]
        result["is_draft"] = True
        result["status"] = str(created.get("status") or "DRAFT")
        return result

    def update_draft(
        self,
        post_id: str,
        title: str | None = None,
        html_content: str | None = None,
        labels: list[str] | None = None,
        blog_id: str | None = None,
        blog_url: str | None = None,
    ) -> dict[str, Any]:
        """Patch an existing DRAFT post; refuses to modify LIVE or SCHEDULED posts."""
        clean_id = post_id.strip()
        if not clean_id:
            raise ValueError("post_id is required.")

        patch_body: dict[str, Any] = {}
        if title is not None:
            clean_title = title.strip()
            if not clean_title:
                raise ValueError("title cannot be set to an empty string.")
            patch_body["title"] = clean_title
        if html_content is not None:
            if not html_content.strip():
                raise ValueError("html_content cannot be set to an empty string.")
            patch_body["content"] = html_content
        if labels is not None:
            patch_body["labels"] = [lbl.strip() for lbl in labels if lbl and lbl.strip()]

        if not patch_body:
            raise ValueError("Provide at least one field (title, html_content, or labels) to update.")

        target = self.resolve_target_blog(blog_id=blog_id, blog_url=blog_url)
        service = self._get_service()

        existing = (
            service.posts()
            .get(blogId=target["blog_id"], postId=clean_id)
            .execute()
        )
        existing_status = str(existing.get("status", "")).upper()
        if existing_status != "DRAFT":
            raise DraftOnlyViolationError(
                f"Refusing to modify post '{clean_id}' because its status is '{existing_status or 'UNKNOWN'}'. "
                "This plugin is strictly draft-only and only modifies posts in DRAFT status."
            )

        updated = (
            service.posts()
            .patch(blogId=target["blog_id"], postId=clean_id, body=patch_body)
            .execute()
        )
        result = _simplify_post(updated, include_content=False)
        result["blog_id"] = target["blog_id"]
        result["blog_name"] = target["name"]
        result["blog_url"] = target["url"]
        result["dashboard_url"] = target["dashboard_url"]
        return result
