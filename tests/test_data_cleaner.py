from pathlib import Path

import pytest

from parsing.data_cleaner import clean_apartments_data, load_posts, split_raw_posts
from parsing.image_reader import read_text_from_image

SAMPLE_POSTS = Path(__file__).resolve().parent.parent / "sample_data" / "sample_posts.json"


def test_split_raw_posts_from_scraper_output():
    raw = "דירת 3 חדרים 6000 ש\"ח\n\n--- מודעה הבאה ---\n\nדירת 2 חדרים 4500 ש\"ח\n\n--- מודעה הבאה ---\n\n"
    posts = split_raw_posts(raw)
    assert [post["id"] for post in posts] == ["1", "2"]


def test_raw_string_input_still_works():
    apartments = clean_apartments_data("דירת 3 חדרים 6000 ש\"ח\n\n--- מודעה הבאה ---\n\nמוכר אופניים")
    assert len(apartments) == 1
    assert apartments[0]["price"] == 6000


def test_text_only_sample_posts(monkeypatch):
    # Skip OCR here so this test runs even without Tesseract installed.
    monkeypatch.setattr("parsing.data_cleaner.read_text_from_image", lambda image: "")
    posts = [post for post in load_posts(SAMPLE_POSTS) if not post["images"]]
    apartments = {apt["post_id"]: apt for apt in clean_apartments_data(posts)}

    assert set(apartments) == {"1", "2", "6"}  # seeker post 3 and sofa post 7 are dropped
    assert apartments["2"]["price"] == 5200
    assert apartments["6"]["rooms"] == 4.5
    assert apartments["6"]["floor"] == 0


def tesseract_available():
    try:
        import pytesseract
        pytesseract.get_tesseract_version()
        return "heb" in pytesseract.get_languages()
    except Exception:
        return False


@pytest.mark.skipif(not tesseract_available(), reason="Tesseract with Hebrew is not installed")
def test_image_posts_are_read_with_ocr():
    apartments = {apt["post_id"]: apt for apt in clean_apartments_data(load_posts(SAMPLE_POSTS))}

    assert apartments["4"]["price"] == 6200
    assert apartments["4"]["rooms"] == 3.5
    assert apartments["4"]["city"] == "רמת גן"
    assert apartments["4"]["source"] == "text+image"
    assert apartments["5"]["price"] == 4300
    assert apartments["5"]["neighborhood"] == "כרמליה"
    assert apartments["5"]["source"] == "image"


@pytest.mark.skipif(not tesseract_available(), reason="Tesseract with Hebrew is not installed")
def test_missing_image_returns_empty_text():
    assert read_text_from_image("does/not/exist.png") == ""


def test_groups_file_skips_comments_and_blank_lines(tmp_path):
    from main import read_groups
    groups_file = tmp_path / "groups.txt"
    groups_file.write_text("# my groups\nhttps://www.facebook.com/groups/1/\n\n  https://www.facebook.com/groups/2/  \n")
    assert read_groups(groups_file) == ["https://www.facebook.com/groups/1/", "https://www.facebook.com/groups/2/"]
    assert read_groups(tmp_path / "missing.txt") == []
