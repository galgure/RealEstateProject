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
    service = Service(ChromeDriverManager().install())
    return webdriver.Chrome(service=service, options=options)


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
            return message.get_text(separator="\n", strip=True)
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


def extract_posts_from_html(html):
    """Find all posts on the page and return them as {"id", "text", "images"} dicts."""
    soup = BeautifulSoup(html, "html.parser")
    feed = soup.find("div", attrs={"role": "feed"})
    post_elements = feed.find_all("div", recursive=False) if feed else soup.find_all("div", attrs={"role": "article"})

    posts = []
    for element in post_elements:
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

        driver.get(group_url)
        time.sleep(6)

        posts = {}
        for scroll in range(1, scrolls + 1):
            expand_long_posts(driver)
            # Facebook removes posts that scrolled far off screen, so we collect after every scroll.
            for post in extract_posts_from_html(driver.page_source):
                posts[post["id"]] = post
            print(f"Scroll {scroll}/{scrolls}: {len(posts)} posts so far")
            driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(3)
    finally:
        driver.quit()

    return list(posts.values())
