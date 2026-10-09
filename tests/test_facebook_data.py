from facebook_data import extract_posts_from_html

# A trimmed-down copy of how a Facebook group feed is structured.
GROUP_PAGE = """
<div role="feed">
  <div>
    <a href="https://www.facebook.com/groups/123/posts/111/">time</a>
    <img src="https://scontent.xx.fbcdn.net/profile.jpg" width="40" height="40">
    <div data-ad-rendering-role="story_message"><div dir="auto">דירת 3 חדרים בתל אביב</div><div dir="auto">6,000 ש"ח</div></div>
  </div>
  <div>
    <a href="https://www.facebook.com/groups/123/permalink/222/">time</a>
    <div data-ad-comet-preview="message"><div dir="auto">פרטים בתמונה</div></div>
    <img src="https://scontent.xx.fbcdn.net/flyer.jpg">
    <img src="https://static.xx.fbcdn.net/emoji.png" width="16" height="16">
  </div>
  <div><span>Suggested for you</span></div>
</div>
"""


def test_extracts_text_images_and_ids():
    posts = extract_posts_from_html(GROUP_PAGE)

    assert len(posts) == 2  # the empty "suggested" block is skipped
    assert posts[0] == {"id": "111", "text": 'דירת 3 חדרים בתל אביב\n6,000 ש"ח', "images": []}
    assert posts[1]["id"] == "222"
    assert posts[1]["images"] == ["https://scontent.xx.fbcdn.net/flyer.jpg"]


def test_page_without_posts_returns_empty_list():
    assert extract_posts_from_html("<html><body>Log in to Facebook</body></html>") == []
