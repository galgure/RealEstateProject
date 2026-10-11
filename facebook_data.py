"""
Collect posts (text + photos) from a Facebook group with Selenium.

How it works:
1. Opens Chrome with its own saved profile, so you log in to Facebook once
   and stay logged in on later runs.
2. Opens the group, clicks "See more" on long posts and scrolls down
   to load more posts.
3. Reads each post's text and photo links from the page.

Facebook changes its page layout often, so if no posts are found, the
selectors in `extract_posts_from_html` are the place to update.

Note: Facebook's terms of service restrict automated collection of data.
Keep runs small, use it for learning and personal research only.
"""

import hashlib
import re
import time
from pathlib import Path

from bs4 import BeautifulSoup

PROFILE_DIR = Path(__file__).resolve().parent / ".chrome_profile"  # holds your login, never commit it
DEBUG_PAGE = Path(__file__).resolve().parent / "output" / "last_group_page.html"

# Facebook marks the main text of a post with one of these attributes.
MESSAGE_SELECTORS = [
    '[data-ad-rendering-role="story_message"]',
    '[data-ad-comet-preview="message"]',
    '[data-ad-preview="message"]',
]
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


def scrape_facebook_group(group_url, scrolls=10):
    """Open the group in Chrome and return the posts found after scrolling `scrolls` times."""
    print("Opening Chrome...")
    driver = open_browser()
    try:
        driver.get("https://www.facebook.com/")
        time.sleep(3)
        # Facebook sets the "c_user" cookie only when you are logged in.
        # Without logging in, a group shows just one or two preview posts.
        while not driver.get_cookie("c_user"):
            input("\nLog in to Facebook in the Chrome window and finish any security checks.\n"
                  "Take your time, Chrome stays open. When you see your Facebook feed, "
                  "come back here and press Enter...")
        print("Logged in. Opening the group...")

        driver.get(group_url)  # share links (facebook.com/share/g/...) redirect to the group itself
        time.sleep(5)
        driver.get(newest_first(driver.current_url))
        time.sleep(5)

        posts = {}
        for scroll in range(1, scrolls + 1):
            expand_long_posts(driver)
            # Facebook removes posts that scrolled far off screen, so we collect after every scroll.
            for post in extract_posts_from_html(driver.page_source):
                posts[post["id"]] = post
            print(f"Scroll {scroll}/{scrolls}: {len(posts)} posts so far")
            scroll_and_wait(driver)

        # Keep a copy of the last page so the selectors can be fixed if Facebook changes its layout.
        DEBUG_PAGE.parent.mkdir(exist_ok=True)
        DEBUG_PAGE.write_text(driver.page_source, encoding="utf-8")
    finally:
        driver.quit()

    return list(posts.values())
