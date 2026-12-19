import json

import pytest

from scrapers import yad2_data
from parsing.data_cleaner import clean_apartments_data
from scrapers.yad2_data import extract_listings_from_html, listing_to_apartment, page_url

# A trimmed-down copy of the JSON Yad2's Next.js pages carry. The listings sit
# several levels deep, split into lists by kind of ad.
LISTING = {
    "token": "abc123",
    "adType": "private",
    "price": 7800,
    "address": {
        "city": {"text": "תל אביב יפו"},
        "neighborhood": {"text": "הצפון הישן - החלק הצפוני"},
        "street": {"text": "דיזנגוף"},
        "house": {"number": 200, "floor": 3},
    },
    "additionalDetails": {"property": {"text": "דירה"}, "roomsCount": 3, "squareMeter": 75},
    "metaData": {"coverImage": "https://img.yad2.co.il/a.jpg",
                 "images": ["https://img.yad2.co.il/a.jpg", "https://img.yad2.co.il/b.jpg"]},
    "tags": [{"name": "מעלית"}, {"name": "חניה"}],
}
AGENCY_LISTING = {
    "token": "def456",
    "price": "9,500 ₪",
    "address": {"city": {"text": "תל אביב יפו"}, "neighborhood": {"text": "פלורנטין"}},
    "additionalDetails": {"roomsCount": 2.5},
}
PAGE_DATA = {"props": {"pageProps": {"dehydratedState": {"queries": [
    {"state": {"data": {"private": [LISTING], "agency": [AGENCY_LISTING], "platinum": [LISTING]}}},
]}}}}


def page(data):
    return f'<html><body><script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script></body></html>'


def test_listings_are_found_anywhere_in_the_page_json():
    posts = extract_listings_from_html(page(PAGE_DATA))

    assert [post["id"] for post in posts] == ["yad2-abc123", "yad2-def456"]  # the promoted copy counts once
    assert all(post["site"] == "yad2" for post in posts)
    assert posts[0]["data"]["token"] == "abc123"  # the raw layer keeps Yad2's own JSON
    assert posts[0]["images"] == ["https://img.yad2.co.il/a.jpg", "https://img.yad2.co.il/b.jpg"]
    assert posts[0]["text"].startswith('דירה להשכרה, 3 חדרים, 75 מ"ר, קומה 3, דיזנגוף 200, הצפון הישן, תל אביב, 7,800 ₪')


def test_listing_fields_are_copied_not_parsed():
    apartment = listing_to_apartment(LISTING)

    assert (apartment.price, apartment.rooms, apartment.size_sqm, apartment.floor) == (7800, 3, 75, 3)
    assert apartment.city == "תל אביב"            # the same spelling as the Facebook parser
    assert apartment.neighborhood == "הצפון הישן"  # Yad2's long name mapped to the reference list
    assert (apartment.street, apartment.house_number) == ("דיזנגוף", 200)
    assert apartment.broker is False
    assert apartment.features == ["parking", "elevator"]
    assert apartment.phone is None
    assert apartment.source == "yad2"


def test_listing_from_the_agency_list_is_a_broker():
    [_, agency] = extract_listings_from_html(page(PAGE_DATA))
    apartment = listing_to_apartment(agency["data"])

    assert apartment.broker is True
    assert apartment.price == 9500  # a price written as text
    assert apartment.rooms == 2.5


def test_page_without_listings_returns_empty_list():
    assert extract_listings_from_html("<html><body>Are you for real?</body></html>") == []
    assert yad2_data.is_bot_check("<html><body>ShieldSquare Captcha</body></html>")
    assert not yad2_data.is_bot_check(page(PAGE_DATA))


def test_page_links():
    search = "https://www.yad2.co.il/realestate/rent?city=5000&page=4"
    assert page_url(search, 1) == "https://www.yad2.co.il/realestate/rent?city=5000"
    assert page_url(search, 2) == "https://www.yad2.co.il/realestate/rent?city=5000&page=2"
    assert yad2_data.item_link("yad2-abc123") == "https://www.yad2.co.il/realestate/item/abc123"
    assert yad2_data.item_link("12345") is None


def test_cleaner_uses_yad2_fields_and_skips_ocr(monkeypatch):
    monkeypatch.setattr("parsing.data_cleaner.read_text_from_image", lambda image: pytest.fail("Yad2 photos aren't read"))
    posts = extract_listings_from_html(page(PAGE_DATA))

    [first, second] = clean_apartments_data(posts)
    assert first["post_id"] == "yad2-abc123"
    assert first["price"] == 7800 and first["features"] == "parking, elevator"
    assert second["broker"] is True


class FakeDriver:
    def __init__(self, pages):
        self.pages, self.page_source, self.visited = pages, "", []

    def get(self, url):
        self.visited.append(url)
        self.page_source = self.pages.get(url, page({}))

    def quit(self):
        pass


def test_searches_read_page_by_page_and_failures_dont_stop_others(monkeypatch, tmp_path):
    monkeypatch.setattr(yad2_data.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(yad2_data, "DEBUG_PAGE", tmp_path / "last_yad2_page.html")
    good = "https://www.yad2.co.il/realestate/rent?city=5000"
    driver = FakeDriver({good: page(PAGE_DATA), page_url(good, 2): page({"private": [{**LISTING, "token": "x9"}]})})

    results = list(yad2_data.scrape_searches(["https://www.yad2.co.il/empty", good], pages=3,
                                             browser_factory=lambda: driver))

    [(_, empty_posts, error, _), (_, posts, no_error, caught_up)] = results
    assert empty_posts == [] and "No listings" in error  # the first search failed, the second still ran
    assert no_error is None and caught_up is None
    assert {post["id"] for post in posts} == {"yad2-abc123", "yad2-def456", "yad2-x9"}
    assert page_url(good, 3) in driver.visited  # page 3 was empty, so it stopped there


def test_price_zero_means_no_price():
    assert listing_to_apartment({**LISTING, "price": 0}).price is None


def test_yes_no_switches_become_features_not_words():
    listing = {**LISTING, "tags": [{"name": "מקבלן"}],
               "inProperty": {"isEarlyAccess": True, "includeElevator": True, "includeParking": False}}
    assert listing_to_apartment(listing).features == ["elevator"]
    assert "isEarlyAccess" not in yad2_data.summary_text(listing)


def test_parking_spot_is_not_an_apartment():
    parking = {**LISTING, "token": "p1", "price": 800,
               "additionalDetails": {"property": {"text": "חניה"}, "roomsCount": 1, "squareMeter": 7}}
    posts = extract_listings_from_html(page({"private": [LISTING, parking]}))
    assert [record["post_id"] for record in clean_apartments_data(posts)] == ["yad2-abc123"]
