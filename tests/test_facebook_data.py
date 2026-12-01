import os
from pathlib import Path

import facebook_data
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


def feed_with_posts(post_ids):
    """A group page with one post per id, newest first."""
    posts = "".join(
        f'<div aria-posinset="{n}"><a href="/groups/123/posts/{post_id}/">time</a>'
        f'<div data-ad-rendering-role="story_message">דירה {post_id} 5,000 ש"ח</div></div>'
        for n, post_id in enumerate(post_ids, start=1)
    )
    return f'<div role="feed">{posts}</div>'


class FakeDriver:
    """Pretends to be Chrome: each scroll shows 3 more posts of a long group."""

    def __init__(self, total_posts=30):
        self.all_ids = [str(1000 - n) for n in range(total_posts)]  # newest first
        self.shown = 3
        self.current_url = "https://www.facebook.com/groups/123/"

    @property
    def page_source(self):
        return feed_with_posts(self.all_ids[:self.shown])

    def get(self, url):
        pass

    def find_elements(self, *args):
        return []


def run_collect(monkeypatch, driver, known_ids, max_scrolls=30):
    monkeypatch.setattr(facebook_data.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(facebook_data, "DEBUG_PAGE", Path(os.devnull))

    def scroll(driver):
        driver.shown += 3
    monkeypatch.setattr(facebook_data, "scroll_and_wait", scroll)
    return facebook_data.collect_group_posts(driver, "https://www.facebook.com/groups/123/", max_scrolls, known_ids)


def test_stops_scrolling_once_it_reaches_saved_posts(monkeypatch):
    driver = FakeDriver()
    known = set(driver.all_ids[6:])  # everything after the 6 newest posts was saved last run
    posts, caught_up = run_collect(monkeypatch, driver, known)
    assert caught_up
    # 6 new posts + the first STOP_AFTER_KNOWN saved ones, not all 30
    assert len(posts) < 15
    assert {post["id"] for post in posts} >= set(driver.all_ids[:6])


def test_first_run_scrolls_up_to_the_limit(monkeypatch):
    driver = FakeDriver()
    posts, caught_up = run_collect(monkeypatch, driver, known_ids=set(), max_scrolls=4)
    assert len(posts) == 12  # 4 scrolls x 3 posts, nothing known so no early stop
    assert not caught_up  # hit the limit without reaching saved posts


class DyingDriver(FakeDriver):
    """A Chrome that closes the first time it loads a page, like after the Mac sleeps."""

    def __init__(self, crash):
        super().__init__()
        self.crash = crash

    def get(self, url):
        if self.crash and "groups" in url:
            self.dead = True
            raise RuntimeError("invalid session id\nStacktrace: ...")

    @property
    def current_url(self):
        if getattr(self, "dead", False):
            raise RuntimeError("invalid session id")
        return "https://www.facebook.com/groups/123/"

    @current_url.setter
    def current_url(self, value):
        pass

    def get_cookie(self, name):
        return {"value": "1"}

    def quit(self):
        pass


def test_dead_chrome_is_reopened_and_the_group_retried(monkeypatch):
    monkeypatch.setattr(facebook_data.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(facebook_data, "DEBUG_PAGE", Path(os.devnull))
    monkeypatch.setattr(facebook_data, "scroll_and_wait", lambda driver: None)
    browsers = iter([DyingDriver(crash=True), DyingDriver(crash=False)])

    results = list(facebook_data.scrape_groups(
        ["https://www.facebook.com/groups/123/"], max_scrolls=1, browser_factory=lambda: next(browsers)))

    url, posts, error, _ = results[0]
    assert error is None
    assert len(posts) == 3


class LoggedOutDriver(DyingDriver):
    """A Chrome whose saved profile Facebook logged out: no c_user cookie, the sign-in page instead."""

    def __init__(self):
        super().__init__(crash=False)
        self.closed = False

    @property
    def page_source(self):
        return "<html>Log in to Facebook</html>"

    def get_cookie(self, name):
        return None

    def quit(self):
        self.closed = True


def test_a_logged_out_scheduled_run_skips_facebook_instead_of_crashing(monkeypatch, tmp_path):
    monkeypatch.setattr(facebook_data.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(facebook_data, "LOGIN_PAGE", tmp_path / "login.html")
    monkeypatch.setattr(facebook_data.sys.stdin, "isatty", lambda: False)
    driver = LoggedOutDriver()
    groups = ["https://www.facebook.com/groups/1/", "https://www.facebook.com/groups/2/"]

    results = list(facebook_data.scrape_groups(groups, browser_factory=lambda: driver))

    assert [url for url, *_ in results] == groups
    assert all(posts == [] and error.startswith("Facebook logged out") for _, posts, error, _ in results)
    assert driver.closed
    assert "Log in" in (tmp_path / "login.html").read_text()
