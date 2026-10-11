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


# Real pages wrap all posts in one big element, with no aria-posinset numbering.
WRAPPED_PAGE = """
<div role="feed"><div class="wrapper">
  <div class="x"><div class="y">
    <a href="/groups/123/posts/111/">time</a>
    <div data-ad-rendering-role="story_message">דירה ראשונה 5,000 ש"ח</div>
  </div></div>
  <div class="x"><div class="y">
    <a href="/groups/123/posts/222/">time</a>
    <div data-ad-rendering-role="story_message">דירה שנייה 6,000 ש"ח</div>
    <img src="https://scontent.xx.fbcdn.net/second.jpg">
  </div></div>
</div></div>
"""

NUMBERED_PAGE = """
<div aria-posinset="1"><a href="/groups/1/posts/1/">t</a><div data-ad-preview="message">ראשון</div></div>
<div aria-posinset="2"><a href="/groups/1/posts/2/">t</a><img src="https://scontent.xx.fbcdn.net/only-photo.jpg"></div>
"""


def test_posts_inside_one_wrapper_are_split():
    posts = extract_posts_from_html(WRAPPED_PAGE)

    assert [post["id"] for post in posts] == ["111", "222"]
    assert posts[1]["text"] == 'דירה שנייה 6,000 ש"ח'
    assert posts[1]["images"] == ["https://scontent.xx.fbcdn.net/second.jpg"]


def test_numbered_posts_include_photo_only_posts():
    posts = extract_posts_from_html(NUMBERED_PAGE)

    assert [post["id"] for post in posts] == ["1", "2"]
    assert posts[1] == {"id": "2", "text": "", "images": ["https://scontent.xx.fbcdn.net/only-photo.jpg"]}


def test_newest_first_adds_sorting_once():
    from facebook_data import newest_first

    assert newest_first("https://www.facebook.com/groups/123/") == \
        "https://www.facebook.com/groups/123/?sorting_setting=CHRONOLOGICAL"
    assert newest_first("https://www.facebook.com/groups/123/?ref=share") == \
        "https://www.facebook.com/groups/123/?ref=share&sorting_setting=CHRONOLOGICAL"
    assert newest_first("https://www.facebook.com/groups/123/?sorting_setting=TOP") == \
        "https://www.facebook.com/groups/123/?sorting_setting=TOP"
