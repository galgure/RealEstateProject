"""
Collect apartments for rent from Yad2, the second source next to Facebook.

How it works:
1. Opens the same Chrome as the Facebook scraper (no login is needed for Yad2).
2. Opens each Yad2 search link from yad2.txt, page by page.
3. Yad2 builds its pages with Next.js, which puts all the listings of the page
   as JSON inside a <script id="__NEXT_DATA__"> tag. We read that JSON instead
   of the visible page, so a change to Yad2's design doesn't break the scraper.
4. Each listing becomes a "post" like a Facebook post: an id ("yad2-<token>"),
   a short Hebrew summary as its text, its photos, and the original JSON in
   `data`, so the raw layer keeps everything Yad2 gave us.

Unlike Facebook posts, Yad2 listings already have separate fields (price,
rooms, size, floor, street...), so `listing_to_apartment` copies them instead
of running the Hebrew text parser.

If Yad2 changes the JSON, the last page is saved to output/last_yad2_page.html,
so the field names in `listing_to_apartment` can be fixed.

Note: Yad2's terms of use restrict automated collection of data. Keep runs
small (a few pages, three times a day), for learning and personal research only,
and never publish the collected data.
"""

import json
import random
import re
import sys
import time
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from parsing.apartment_parser import (
    FEATURE_KEYWORDS, TEL_AVIV_NEIGHBORHOODS, TEL_AVIV_STREETS, Apartment, extract_features, extract_listing_type,
    find_known_places,
)

DEBUG_PAGE = Path(__file__).resolve().parent.parent / "output" / "last_yad2_page.html"
ITEM_LINK = "https://www.yad2.co.il/realestate/item/{token}"
# Yad2 isn't sorted by date, so every run reads the first few pages of each search.
PAGES_PER_SEARCH = 3
# Pause between pages, in seconds, so the visits don't come in a fast, regular rhythm.
PAUSE_BETWEEN_PAGES = (15, 40)
# Words Yad2 shows on its "are you a robot?" page.
BOT_CHECK = re.compile(r"ShieldSquare|captcha|Are you for real|אני לא רובוט|בדיקת אבטחה", re.IGNORECASE)


# --- Reading listings from a page -------------------------------------------------

def page_url(search_url, page):
    """The search link for one page of results (page 1 is the link itself)."""
    parts = urlsplit(search_url)
    query = [(key, value) for key, value in parse_qsl(parts.query) if key != "page"]
    if page > 1:
        query.append(("page", str(page)))
    return urlunsplit(parts._replace(query=urlencode(query)))


def page_json(html):
    """The JSON Next.js puts in the page, or None when the page has none."""
    script = BeautifulSoup(html, "html.parser").find("script", id="__NEXT_DATA__")
    if script is None or not script.string:
        return None
    try:
        return json.loads(script.string)
    except json.JSONDecodeError:
        return None


def _looks_like_listing(value):
    return isinstance(value, dict) and isinstance(value.get("token"), str) and "price" in value \
        and ("address" in value or "additionalDetails" in value)


def find_listings(data, path=()):
    """Every listing in the page JSON, wherever Yad2 put it, as (listing, path) pairs.

    Yad2 splits the results into lists like "private", "agency" and "platinum"
    (promoted ads), several levels deep. Instead of hard-coding where they are,
    we look through the whole JSON for objects that have a token and a price.
    The path (the keys on the way down) tells us which list the listing was in.
    """
    if _looks_like_listing(data):
        yield data, path
        return
    if isinstance(data, dict):
        for key, value in data.items():
            yield from find_listings(value, path + (str(key),))
    elif isinstance(data, list):
        for value in data:
            yield from find_listings(value, path)


def extract_listings_from_html(html):
    """All listings on a Yad2 page, as posts: {"id", "text", "images", "site", "data"}."""
    data = page_json(html)
    if data is None:
        return []
    posts = {}
    for listing, path in find_listings(data):
        listing = dict(listing)
        if "agency" in path and not listing.get("adType"):
            listing["adType"] = "agency"  # the list it came from is the only sign of a broker
        post_id = f"yad2-{listing['token']}"
        posts[post_id] = {
            "id": post_id,
            "text": summary_text(listing),
            "images": listing_images(listing),
            "site": "yad2",
            "data": listing,
        }
    return list(posts.values())


# --- From a Yad2 listing to an apartment ------------------------------------------

def _text(value):
    """Yad2 often wraps a value as {"id": 5000, "text": "תל אביב יפו"}: keep the text."""
    if isinstance(value, dict):
        value = value.get("text")
    return value.strip() if isinstance(value, str) and value.strip() else None


def _number(value):
    """A number from 7500, "7500", "7,500 ₪" or "3.5"; None when there isn't one."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    match = re.search(r"\d[\d,]*(?:\.\d+)?", str(value))
    return float(match.group().replace(",", "")) if match else None


def _int(value):
    number = _number(value)
    return int(number) if number is not None else None


def _get(data, *keys):
    """data[key1][key2]..., or None when a key is missing."""
    for key in keys:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def _known_name(name, places):
    """The spelling the Facebook parser uses, so both sources count as one place.

    Yad2 writes "הצפון הישן - החלק הצפוני", the parser saves "הצפון הישן".
    """
    if not name:
        return None
    found = find_known_places(name, places)
    return found[0][1] if found else name


def listing_tags(listing):
    """The listing's tags ("מעלית", "חניה", "מקבלן"...) as words.

    Only lists are read here. Yad2 also has yes/no switches like
    {"inProperty": {"includeElevator": true}}; those are in `switch_features()`.
    """
    words = []
    for key in ("tags", "inProperty", "features"):
        tags = listing.get(key)
        for tag in tags if isinstance(tags, list) else []:
            word = _text(tag) or (tag.get("name") if isinstance(tag, dict) else None)
            if word:
                words.append(word)
    return words


# Yad2 property types that aren't a home (a parking spot or a storage room for rent).
NOT_A_HOME = ("חניה", "חנייה", "מחסן", "מגרש", "חנות", "משרד", "מבנה תעשיה", "קרקע")


def is_a_home(listing):
    property_type = _text(_get(listing, "additionalDetails", "property")) or ""
    return not any(word in property_type for word in NOT_A_HOME)


# Part of the name of a Yad2 yes/no switch -> our feature name.
SWITCH_FEATURES = {
    "elevator": "elevator", "parking": "parking", "balcon": "balcony", "securityroom": "safe_room",
    "shelter": "safe_room", "mamad": "safe_room", "furni": "furnished", "aircondition": "air_conditioning",
    "pet": "pets_allowed",
}


def switch_features(listing):
    """Features from Yad2's yes/no switches, like {"inProperty": {"includeElevator": true}}."""
    found = set()
    switches = listing.get("inProperty")
    for name, on in (switches.items() if isinstance(switches, dict) else []):
        if on is True:
            found.update(feature for part, feature in SWITCH_FEATURES.items() if part in name.lower())
    return found


def listing_images(listing):
    meta = listing.get("metaData") or {}
    images = [meta.get("coverImage"), *(meta.get("images") or [])]
    return list(dict.fromkeys(image for image in images if isinstance(image, str) and image.startswith("http")))


def listing_to_apartment(listing):
    """Copy Yad2's own fields into an Apartment."""
    address = listing.get("address") or {}
    details = listing.get("additionalDetails") or {}
    city = _text(address.get("city"))
    if city and city.replace("-", " ").startswith("תל אביב"):
        city = "תל אביב"  # "תל אביב יפו" on Yad2, "תל אביב" in the Facebook parser
    description = " ".join(filter(None, [_text(listing.get("description")), *listing_tags(listing)]))
    ad_type = listing.get("adType")
    price = _int(listing.get("price"))
    return Apartment(
        price=price or None,  # Yad2 writes 0 when the listing has no price
        rooms=_number(details.get("roomsCount") or listing.get("rooms")),
        size_sqm=_int(details.get("squareMeter") or listing.get("squareMeter")),
        floor=_int(_get(address, "house", "floor") if _get(address, "house", "floor") is not None
                   else listing.get("floor")),
        city=city,
        neighborhood=_known_name(_text(address.get("neighborhood")), TEL_AVIV_NEIGHBORHOODS),
        street=_known_name(_text(address.get("street")), TEL_AVIV_STREETS),
        house_number=_int(_get(address, "house", "number")),
        phone=None,  # Yad2 shows the phone only after a click, so the listing doesn't have it
        entry_date=None,
        broker=(ad_type == "agency") if ad_type in ("agency", "private") else None,
        # In FEATURE_KEYWORDS order, like the Facebook parser.
        features=[feature for feature in FEATURE_KEYWORDS
                  if feature in set(extract_features(description)) | switch_features(listing)],
        listing_type=extract_listing_type(description),
        source="yad2",
        parser="yad2",
    )


def summary_text(listing):
    """A short Hebrew description of the listing, saved as the post text.

    It shows in the alerts and in the database, and gives the duplicate check
    some text to compare when a listing has no address.
    """
    apartment = listing_to_apartment(listing)
    property_type = _text(_get(listing, "additionalDetails", "property")) or "דירה"
    parts = [f"{property_type} להשכרה"]
    if apartment.rooms is not None:
        parts.append(f"{apartment.rooms:g} חדרים")
    if apartment.size_sqm:
        parts.append(f'{apartment.size_sqm} מ"ר')
    if apartment.floor is not None:
        parts.append(f"קומה {apartment.floor}")
    street = " ".join(str(part) for part in (apartment.street, apartment.house_number) if part)
    parts += [place for place in (street, apartment.neighborhood, apartment.city) if place]
    if apartment.price:
        parts.append(f"{apartment.price:,} ₪")
    lines = [", ".join(parts)]
    tags = listing_tags(listing)
    if tags:
        lines.append(", ".join(tags))
    description = _text(listing.get("description"))
    if description:
        lines.append(description)
    return "\n".join(lines)


def item_link(post_id):
    """The listing's page on Yad2, for a post id like "yad2-abc123"."""
    return ITEM_LINK.format(token=post_id[len("yad2-"):]) if str(post_id).startswith("yad2-") else None


# --- Scraping ---------------------------------------------------------------------

def is_bot_check(html):
    return page_json(html) is None and bool(BOT_CHECK.search(html))


def open_page(driver, url):
    """Open one results page. If Yad2 asks "are you a robot?", let the person solve it."""
    driver.get(url)
    time.sleep(random.uniform(4, 7))
    if not is_bot_check(driver.page_source):
        return driver.page_source
    if not sys.stdin.isatty():
        raise RuntimeError("Yad2 showed its robot check. Run `python main.py --yad2-only` once by hand and solve it.")
    input("\nYad2 is asking you to prove you're not a robot. Solve it in the Chrome window,\n"
          "and when you see the apartments, come back here and press Enter...")
    time.sleep(2)
    return driver.page_source


def collect_search(driver, search_url, pages=PAGES_PER_SEARCH):
    """Read the first `pages` pages of one search and return its posts."""
    posts = {}
    for page in range(1, pages + 1):
        if page > 1:
            time.sleep(random.uniform(*PAUSE_BETWEEN_PAGES))
        html = open_page(driver, page_url(search_url, page))
        found = extract_listings_from_html(html)
        DEBUG_PAGE.parent.mkdir(exist_ok=True)
        DEBUG_PAGE.write_text(html, encoding="utf-8")
        print(f"Page {page}/{pages}: {len(found)} listings")
        if not found:
            if page == 1:
                raise RuntimeError(f"No listings found on the page. Check {DEBUG_PAGE.name}.")
            break  # past the last page of results
        for post in found:
            posts[post["id"]] = post
    return list(posts.values())


def scrape_searches(search_urls, pages=PAGES_PER_SEARCH, browser_factory=None):
    """Open Chrome once and collect every Yad2 search.

    Yields (search_url, posts, error, caught_up) for each search, the same shape
    as facebook_data.scrape_groups(), so main.py handles both sources the same
    way. caught_up is None: Yad2 isn't sorted by date, so we can't tell.
    """
    if browser_factory is None:
        from scrapers.facebook_data import open_browser  # the same Chrome and profile as Facebook
        browser_factory = open_browser
    print("Opening Chrome for Yad2...")
    driver = browser_factory()
    try:
        for number, search_url in enumerate(search_urls):
            if number > 0:
                time.sleep(random.uniform(*PAUSE_BETWEEN_PAGES))
            print(f"\nCollecting Yad2 search {search_url}")
            try:
                yield search_url, collect_search(driver, search_url, pages), None, None
            except Exception as error:  # noqa: BLE001 - one failed search shouldn't stop the others
                message = (getattr(error, "msg", None) or str(error)).strip().splitlines()[0]
                print(f"Failed to collect {search_url}: {message}")
                yield search_url, [], message, None
    finally:
        driver.quit()
