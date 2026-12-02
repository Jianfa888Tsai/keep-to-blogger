"""Unit tests for theme-neutral keep_to_blogger_mcp.formatter."""

from __future__ import annotations

from bs4 import BeautifulSoup

from keep_to_blogger_mcp.formatter import format_draft_html, validate_draft_html


def test_clean_semantic_default_preserves_bold_and_allows_blogspot() -> None:
    md_text = (
        "## Trip Notes\n\n"
        "Remember **passports** and visit [My Blog](https://myblog.blogspot.com/2026/test.html).\n\n"
        "<script>alert('xss')</script>"
    )
    res = format_draft_html(md_text, input_format="markdown", style_preset="clean_semantic")
    assert res["style_preset"] == "clean_semantic"
    assert res["validation"]["valid"] is True
    assert any("Stripped 1 <script>" in w for w in res["validation"]["warnings"])

    soup = BeautifulSoup(res["html"], "html.parser")
    assert soup.find("script") is None
    strong = soup.find("strong")
    assert strong is not None and strong.get_text() == "passports"
    # No forced inline typography in clean_semantic mode
    p_tag = soup.find("p")
    assert p_tag is not None and p_tag.get("style") is None


def test_styled_responsive_opt_in_and_image_validation() -> None:
    styled = format_draft_html(
        "## Idea\n\nKeep **emphasis** intact.",
        input_format="markdown",
        style_preset="styled_responsive",
    )
    assert styled["validation"]["valid"] is True
    assert "clamp(16px" in styled["html"]
    assert "<strong>emphasis</strong>" in styled["html"]

    bad_html = '<p>Local image</p><img src="file:///tmp/pic.png" />'
    validation = validate_draft_html(bad_html)
    assert validation["valid"] is False
    assert any("http(s)://" in err for err in validation["errors"])
