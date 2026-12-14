"""Unit tests for keep_to_blogger_mcp.blogger_client (multi-blog + strictly draft-only)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from keep_to_blogger_mcp.blogger_client import (
    BloggerAuthError,
    BloggerClient,
    BlogSelectionRequiredError,
    DraftOnlyViolationError,
)
from keep_to_blogger_mcp.config import PluginConfig


class _FakeRequest:
    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    def execute(self) -> dict[str, Any]:
        return self._payload


class _FakeBlogsResource:
    def __init__(self, blogs: list[dict[str, Any]]) -> None:
        self._blogs = blogs
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def listByUser(self, **kwargs: Any) -> _FakeRequest:
        self.calls.append(("listByUser", kwargs))
        return _FakeRequest({"items": self._blogs})

    def getByUrl(self, **kwargs: Any) -> _FakeRequest:
        self.calls.append(("getByUrl", kwargs))
        req_url = kwargs["url"].rstrip("/").lower()
        for blog in self._blogs:
            if blog["url"].rstrip("/").lower() == req_url:
                return _FakeRequest(blog)
        return _FakeRequest(self._blogs[0])

    def get(self, **kwargs: Any) -> _FakeRequest:
        self.calls.append(("get", kwargs))
        for blog in self._blogs:
            if blog["id"] == kwargs["blogId"]:
                return _FakeRequest(blog)
        raise KeyError(kwargs["blogId"])


class _FakePostsResource:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.posts_by_id: dict[str, dict[str, Any]] = {
            "101": {
                "id": "101",
                "title": "Existing Draft",
                "status": "DRAFT",
                "url": "",
                "labels": ["Notes"],
            },
            "102": {
                "id": "102",
                "title": "Published Post",
                "status": "LIVE",
                "url": "https://travel.blogspot.com/2026/12/published.html",
                "labels": ["Travel"],
            },
        }

    def list(self, **kwargs: Any) -> _FakeRequest:
        self.calls.append(("list", kwargs))
        status = kwargs.get("status")
        items = [p for p in self.posts_by_id.values() if not status or p["status"] == status]
        return _FakeRequest({"items": items})

    def get(self, **kwargs: Any) -> _FakeRequest:
        self.calls.append(("get", kwargs))
        return _FakeRequest(self.posts_by_id[kwargs["postId"]])

    def insert(self, **kwargs: Any) -> _FakeRequest:
        self.calls.append(("insert", kwargs))
        assert kwargs.get("isDraft") is True
        return _FakeRequest(
            {
                "id": "202",
                "title": kwargs["body"]["title"],
                "status": "DRAFT",
                "url": "",
                "labels": kwargs["body"]["labels"],
            }
        )

    def patch(self, **kwargs: Any) -> _FakeRequest:
        self.calls.append(("patch", kwargs))
        existing = dict(self.posts_by_id[kwargs["postId"]])
        existing.update({k: v for k, v in kwargs["body"].items()})
        return _FakeRequest(existing)


class _FakeService:
    def __init__(self, blogs: list[dict[str, Any]]) -> None:
        self._blogs = _FakeBlogsResource(blogs)
        self._posts = _FakePostsResource()

    def blogs(self) -> _FakeBlogsResource:
        return self._blogs

    def posts(self) -> _FakePostsResource:
        return self._posts


def _make_config(
    tmp_path: Path,
    default_blog_id: str = "",
    default_blog_url: str = "",
) -> PluginConfig:
    return PluginConfig(
        data_dir=tmp_path,
        keep_backend="gkeepapi",
        keep_email="",
        keep_allowed_dirs=[tmp_path],
        keep_max_note_chars=18500,
        keep_keyring_service="keep-to-blogger-mcp",
        keep_takeout_dir=None,
        keep_workspace_sa_path=tmp_path / "sa.json",
        blogger_default_blog_id=default_blog_id,
        blogger_default_blog_url=default_blog_url,
        blogger_client_secret_path=tmp_path / "blogger_client_secret.json",
        blogger_token_path=tmp_path / "blogger_token.json",
    )


def test_list_user_blogs_resolve_by_url_and_single_blog_autoselect(tmp_path: Path) -> None:
    single_blog = [
        {
            "id": "111",
            "name": "Travel Journal",
            "url": "https://travel.blogspot.com/",
            "posts": {"totalItems": 4},
            "status": "LIVE",
        }
    ]
    client = BloggerClient(_make_config(tmp_path), service=_FakeService(single_blog))

    blogs = client.list_user_blogs()
    assert len(blogs) == 1
    assert blogs[0]["dashboard_url"] == "https://www.blogger.com/blog/posts/111"

    resolved = client.resolve_blog_by_url("https://travel.blogspot.com")
    assert resolved["blog_id"] == "111"

    created = client.create_draft(
        title="Tokyo Packing Notes",
        html_content="<p>Light backpack.</p>",
        labels=["Packing"],
    )
    assert created["blog_id"] == "111"
    assert created["status"] == "DRAFT"
    assert created["is_draft"] is True
    assert created["dashboard_url"] == "https://www.blogger.com/blog/posts/111"


def test_multi_blog_requires_selection_unless_specified(tmp_path: Path) -> None:
    two_blogs = [
        {"id": "111", "name": "Travel", "url": "https://travel.blogspot.com/", "posts": {"totalItems": 4}},
        {"id": "222", "name": "Dev Notes", "url": "https://notes.example.com/", "posts": {"totalItems": 12}},
    ]
    service = _FakeService(two_blogs)
    client = BloggerClient(_make_config(tmp_path), service=service)

    with pytest.raises(BlogSelectionRequiredError, match="Multiple Blogger blogs found"):
        client.create_draft(title="Ambiguous", html_content="<p>Hello</p>")

    created = client.create_draft(
        title="Custom Domain Post",
        html_content="<p>Works cleanly.</p>",
        blog_url="https://notes.example.com/",
    )
    assert created["blog_id"] == "222"
    assert created["dashboard_url"] == "https://www.blogger.com/blog/posts/222"

    context = client.get_blog_context(blog_id="222")
    assert context["blog_id"] == "222"
    assert "Published Post" in context["titles"]
    assert "Travel" in context["existing_labels"]


def test_update_draft_allows_draft_and_blocks_live_and_no_publish_methods(tmp_path: Path) -> None:
    single_blog = [
        {"id": "111", "name": "Travel", "url": "https://travel.blogspot.com/", "posts": {"totalItems": 2}}
    ]
    client = BloggerClient(_make_config(tmp_path), service=_FakeService(single_blog))

    updated = client.update_draft("101", title="Updated Draft Title")
    assert updated["title"] == "Updated Draft Title"

    with pytest.raises(DraftOnlyViolationError, match="strictly draft-only"):
        client.update_draft("102", title="Attempt To Mutate Live Post")

    assert not hasattr(BloggerClient, "publish_draft")
    assert not hasattr(BloggerClient, "revert_to_draft")


def test_missing_token_raises_actionable_auth_error(tmp_path: Path) -> None:
    client = BloggerClient(_make_config(tmp_path))
    with pytest.raises(BloggerAuthError, match="setup-blogger"):
        client.list_user_blogs()
