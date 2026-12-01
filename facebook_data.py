"""
Collect posts (text + photos) from a Facebook group with Selenium.

How it works:
1. Opens Chrome with its own saved profile, so you log in to Facebook once
   and stay logged in on later runs.
2. Opens each group sorted by new posts, clicks "See more" on long posts
   and scrolls down to load more posts.
3. Reads each post's text and photo links from the page.
4. Stops scrolling once it reaches posts saved in an earlier run.

Facebook changes its page layout often, so if no posts are found, the
selectors in `extract_posts_from_html` are the place to update.

Note: Facebook's terms of service restrict automated collection of data.
Keep runs small, use it for learning and personal research only.
"""

import hashlib
import random
import re
import sys
import time
from pathlib import Path

from bs4 import BeautifulSoup

PROFILE_DIR = Path(__file__).resolve().parent / ".chrome_profile"  # holds your login, never commit it
DEBUG_PAGE = Path(__file__).resolve().parent / "output" / "last_group_page.html"
LOGIN_PAGE = Path(__file__).resolve().parent / "output" / "last_login_page.html"
NOT_LOGGED_IN = ("Facebook logged out the scraper's Chrome profile. Run `python main.py` once by hand "
                 "in the Terminal and log in again in the Chrome window it opens.")

# Facebook marks the main text of a post with one of these attributes.
MESSAGE_SELECTORS = [
    '[data-ad-rendering-role="story_message"]',
    '[data-ad-comet-preview="message"]',
    '[data-ad-preview="message"]',
]
# After this many posts that are already in the database, the rest of the group is old.
STOP_AFTER_KNOWN = 5
# The first visit to a group only needs recent posts, not its whole history.
FIRST_VISIT_SCROLLS = 10
# Pause between groups, in seconds, so the visits don't come in a fast, regular rhythm.
PAUSE_BETWEEN_GROUPS = (30, 90)
POST_LINK = re.compile(r"/(?:posts|permalink)/(\d+)|[?&]story_fbid=(\d+)|multi_permalinks=(\d+)")


def open_browser():
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service
    from webdriver_manager.chrome import ChromeDriverManager

    options = webdriver.ChromeOptions()
    options.add_argument(f"--user-data-dir={PROFILE_DIR}")
    options.add_argument("--lang=he")
    # Without these, Chrome announces it is automated and Facebook stops loading new posts.
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    service = Service(ChromeDriverManager().install())
    return webdriver.Chrome(service=service, options=options)


def newest_first(url):
    """Ask Facebook to sort the group by new posts instead of "top posts"."""
    separator = "&" if "?" in url else "?"
    return url if "sorting_setting=" in url else f"{url}{separator}sorting_setting=CHRONOLOGICAL"


def scroll_and_wait(driver, max_wait=15):
    """Scroll down step by step, like a person, and wait until new posts finish loading."""
    old_height = driver.execute_script("return document.body.scrollHeight")
    for _ in range(4):
        driver.execute_script("window.scrollBy(0, window.innerHeight * 0.8);")
        time.sleep(0.7)
    for _ in range(max_wait):
        time.sleep(1)
        if driver.execute_script("return document.body.scrollHeight") > old_height:
            time.sleep(1)  # give the new posts a moment to fill in their text
            return


def expand_long_posts(driver):
    """Click every "See more" / "עוד" button so we get the full post text."""
    buttons = driver.find_elements(
        "xpath", "//div[@role='button' and (normalize-space()='עוד' or normalize-space()='See more')]"
    )
    for button in buttons:
        try:
            driver.execute_script("arguments[0].click();", button)
            time.sleep(0.3)
        except Exception:
            pass  # the button disappeared or isn't clickable, skip it


def _post_id(post_element, text):
    for link in post_element.find_all("a", href=True):
        match = POST_LINK.search(link["href"])
        if match:
            return next(group for group in match.groups() if group)
    # No link found: use a short fingerprint of the text so the same post isn't counted twice.
    return "text-" + hashlib.md5(text.encode("utf-8")).hexdigest()[:10]


def _post_text(post_element):
    for selector in MESSAGE_SELECTORS:
        message = post_element.select_one(selector)
        if message:
            text = message.get_text(separator="\n", strip=True)
            # Drop the "See less" / "See more" button text at the end of the post.
            return re.sub(r"\n(?:פחות|עוד|See less|See more)$", "", text)
    return ""


def _size(value):
    """Image width/height attribute as a number (missing or unreadable counts as big)."""
    return int(value) if value and str(value).isdigit() else 999


def _post_images(post_element):
    """Photo links in the post. Profile pictures and emojis are small, so we skip them."""
    images = []
    for img in post_element.find_all("img", src=True):
        src = img["src"]
        is_photo = "scontent" in src and not src.startswith("data:")
        is_tiny = any(_size(img.get(attr)) < 100 for attr in ("width", "height"))
        if is_photo and not is_tiny and src not in images:
            images.append(src)
    return images


def _outermost(elements):
    """Drop elements that sit inside another element of the same list."""
    chosen = set(map(id, elements))
    return [el for el in elements if not any(id(parent) in chosen for parent in el.parents)]


def _find_post_containers(soup):
    """Find the element that wraps each post on the page.

    1. Facebook numbers the posts of a feed with an `aria-posinset` attribute.
    2. If that isn't there, start from each post's text block and climb up the
       page while the bigger element still holds only that one text block.
       The last such element is the whole post (text, photos, link).
    """
    numbered = soup.find_all(attrs={"aria-posinset": True})
    if numbered:
        return _outermost(numbered)

    messages = _outermost([el for selector in MESSAGE_SELECTORS for el in soup.select(selector)])
    messages_inside = {}
    for message in messages:
        for parent in message.parents:
            messages_inside[id(parent)] = messages_inside.get(id(parent), 0) + 1

    containers = []
    for message in messages:
        container = message
        while container.parent is not None and container.parent.name != "[document]" \
                and messages_inside.get(id(container.parent)) == 1:
            container = container.parent
        containers.append(container)
    return containers


def extract_posts_from_html(html):
    """Find all posts on the page and return them as {"id", "text", "images"} dicts."""
    soup = BeautifulSoup(html, "html.parser")
    posts = []
    for element in _find_post_containers(soup):
        text = _post_text(element)
        images = _post_images(element)
        if text or images:
            posts.append({"id": _post_id(element, text + "".join(images)), "text": text, "images": images})
    return posts


class NotLoggedIn(RuntimeError):
    """Facebook shows its sign-in page and nobody is at the keyboard to log in."""


def wait_for_login(driver):
    """Make sure Facebook is logged in before opening a group.

    Facebook sets the "c_user" cookie only when you are logged in. Without it,
    a group shows just one or two preview posts.

    Facebook logs the saved profile out every few weeks (or asks for a
    security check). A scheduled run can't log in by itself, so it raises
    NotLoggedIn and keeps a copy of the page Facebook showed in LOGIN_PAGE.
    """
    driver.get("https://www.facebook.com/")
    time.sleep(3)
    while not driver.get_cookie("c_user"):
        if not sys.stdin.isatty():
            # A scheduled run has nobody at the keyboard, so waiting would hang forever.
            LOGIN_PAGE.parent.mkdir(exist_ok=True)
            LOGIN_PAGE.write_text(driver.page_source, encoding="utf-8")
            reason = " (Facebook asks for a security check)" if "checkpoint" in driver.current_url else ""
            raise NotLoggedIn(NOT_LOGGED_IN + reason)
        input("\nLog in to Facebook in the Chrome window and finish any security checks.\n"
              "Take your time, Chrome stays open. When you see your Facebook feed, "
              "come back here and press Enter...")
    print("Logged in.")


def collect_group_posts(driver, group_url, max_scrolls=10, known_ids=()):
    """Scroll one group and return (posts, caught_up).

    The group is sorted newest first, so once we reach posts that are already
    in the database, everything further down is old too. We stop after seeing
    STOP_AFTER_KNOWN of them instead of always scrolling `max_scrolls` times.
    That keeps scheduled runs short.

    caught_up is False when we hit `max_scrolls` before reaching saved posts,
    which means some posts since the last run may have been missed.
    """
    known_ids = set(known_ids)
    driver.get(group_url)  # share links (facebook.com/share/g/...) redirect to the group itself
    time.sleep(5)
    driver.get(newest_first(driver.current_url))
    time.sleep(5)

    posts = {}
    for scroll in range(1, max_scrolls + 1):
        expand_long_posts(driver)
        # Facebook removes posts that scrolled far off screen, so we collect after every scroll.
        for post in extract_posts_from_html(driver.page_source):
            posts[post["id"]] = post
        already_saved = sum(1 for post_id in posts if post_id in known_ids)
        print(f"Scroll {scroll}/{max_scrolls}: {len(posts)} posts so far, {already_saved} already saved")
        if already_saved >= STOP_AFTER_KNOWN:
            print("Reached posts saved in an earlier run, stopping here.")
            break
        scroll_and_wait(driver)
    caught_up = already_saved >= STOP_AFTER_KNOWN

    # Keep a copy of the last page so the selectors can be fixed if Facebook changes its layout.
    DEBUG_PAGE.parent.mkdir(exist_ok=True)
    DEBUG_PAGE.write_text(driver.page_source, encoding="utf-8")
    return list(posts.values()), caught_up


def browser_is_alive(driver):
    try:
        driver.current_url  # any command fails once Chrome has closed
        return True
    except Exception:  # noqa: BLE001
        return False


def short_error(error):
    """The first line of an error, without Selenium's long stack trace."""
    return (getattr(error, "msg", None) or str(error)).strip().splitlines()[0]


def scrape_groups(group_urls, max_scrolls=10, known_ids=(), visited_groups=(), browser_factory=None):
    """Open Chrome once, log in once, and collect posts from every group.

    Yields (group_url, posts, error, caught_up) for each group. If one group
    fails, the error is reported and the next group still runs. If Chrome
    itself died (for example the Mac went to sleep), it is reopened and the
    group is tried once more. A group not in `visited_groups` is new, so it
    gets at most FIRST_VISIT_SCROLLS scrolls. If Facebook is logged out on a
    scheduled run, every group gets the NOT_LOGGED_IN error instead of the
    whole run stopping, so the Yad2 searches and alerts still run.
    """
    browser_factory = browser_factory or open_browser

    def start_browser():
        print("Opening Chrome...")
        new_driver = browser_factory()
        try:
            wait_for_login(new_driver)
        except NotLoggedIn:
            new_driver.quit()
            raise
        return new_driver

    try:
        driver = start_browser()
    except NotLoggedIn as error:
        print(f"\n{error}\nSkipping the Facebook groups this run.")
        for group_url in group_urls:
            yield group_url, [], str(error), None
        return
    try:
        for number, group_url in enumerate(group_urls):
            if number > 0:
                time.sleep(random.uniform(*PAUSE_BETWEEN_GROUPS))
            scrolls = max_scrolls if group_url in visited_groups else min(max_scrolls, FIRST_VISIT_SCROLLS)
            print(f"\nCollecting posts from {group_url}")
            for attempt in (1, 2):
                try:
                    posts, caught_up = collect_group_posts(driver, group_url, scrolls, known_ids)
                    yield group_url, posts, None, caught_up
                    break
                except Exception as error:  # noqa: BLE001 - any failure in one group shouldn't stop the others
                    if attempt == 1 and not browser_is_alive(driver):
                        print("Chrome closed unexpectedly, reopening it and trying this group again.")
                        driver.quit()
                        driver = start_browser()
                        continue
                    print(f"Failed to collect {group_url}: {short_error(error)}")
                    yield group_url, [], short_error(error), None
                    break
    finally:
        driver.quit()


def scrape_facebook_group(group_url, scrolls=10):
    """Collect posts from a single group (kept for running this file on its own)."""
    for _, posts, error, _ in scrape_groups([group_url], max_scrolls=scrolls):
        if error:
            raise RuntimeError(error)
        return posts
