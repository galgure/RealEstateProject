"""
Stage 1 of the pipeline: turn raw posts into clean apartment records.

Input:  a list of posts, each a dict like {"id": ..., "text": ..., "images": [...]}.
        Yad2 listings also have "site": "yad2" and their original fields in "data".
Output: a list of dicts with only the apartment details (price, rooms, city...),
        ready to save as CSV or JSON.
"""

import csv
import json
from pathlib import Path

from parsing.apartment_parser import Apartment, is_seeker_post, parse_apartment
from parsing.image_reader import read_text_from_image
from scrapers.yad2_data import is_a_home, listing_to_apartment

POST_SEPARATOR = "--- מודעה הבאה ---"


def split_raw_posts(raw_text):
    """Convert the scraper's single long string back into a list of posts."""
    posts = []
    for number, text in enumerate(raw_text.split(POST_SEPARATOR), start=1):
        if len(text.strip()) >= 10:
            posts.append({"id": str(number), "text": text.strip(), "images": []})
    return posts


def load_posts(json_path):
    with open(json_path, encoding="utf-8") as file:
        posts = json.load(file)
    # Image paths in the file are relative to the file itself.
    base_dir = Path(json_path).parent
    for post in posts:
        post["images"] = [
            image if image.startswith("http") else str(base_dir / image)
            for image in post.get("images", [])
        ]
    return posts


def merge(text_result, image_result):
    """Combine details from the post text and from its images.

    The typed text wins when both have a value; the image fills the gaps.
    """
    merged = Apartment(source="text+image")
    for field_name in vars(merged):
        if field_name == "source":
            continue
        text_value = getattr(text_result, field_name)
        image_value = getattr(image_result, field_name)
        if field_name == "features":
            merged.features = sorted(set(text_value) | set(image_value))
        elif field_name == "listing_type":
            # "apartment" is only the default, so a room or sublet found in either one wins.
            merged.listing_type = text_value if text_value != "apartment" else image_value
        else:
            setattr(merged, field_name, text_value if text_value is not None else image_value)
    return merged


def read_images(post):
    """OCR text of the post's images. Read once, then reused from post["image_text"]."""
    if post.get("image_text") is None:
        post["image_text"] = "\n".join(read_text_from_image(image) for image in post.get("images", []))
    return post["image_text"]


def clean_post(post, ai=None):
    """Return a clean Apartment for one post, or None if it isn't a usable listing.

    ai: an ai_parser.AiExtractor to read Facebook posts with the AI model instead of
    the regex rules. Yad2 listings don't need either, they come with their own fields.
    """
    if post.get("site") == "yad2":
        # Yad2 already has separate fields, so there is no text to parse and no flyer to read
        # (its photos are of the apartment).
        listing = post.get("data") or {}
        if not is_a_home(listing):  # a parking spot or storage room, not an apartment
            return None
        apartment = listing_to_apartment(listing)
        return apartment if apartment.has_core_details() else None

    text = post.get("text", "")
    if is_seeker_post(text):
        return None

    image_text = read_images(post)

    if ai is not None:
        apartment = ai.extract(text, image_text, post_id=post.get("id"))
        return apartment if apartment is not None and apartment.has_core_details() else None

    text_result = parse_apartment(text, source="text")
    if image_text.strip():
        image_result = parse_apartment(image_text, source="image")
        apartment = merge(text_result, image_result) if text.strip() else image_result
    else:
        apartment = text_result

    return apartment if apartment.has_core_details() else None


def clean_apartments_data(posts, ai=None):
    """Clean a list of posts (or the scraper's raw string) into apartment dicts.

    With ai (an ai_parser.AiExtractor), Facebook posts are read by the AI model.
    """
    if isinstance(posts, str):
        posts = split_raw_posts(posts)

    print(f"Cleaning {len(posts)} posts...")
    apartments = []
    for post in posts:
        apartment = clean_post(post, ai=ai)
        if apartment is not None:
            record = {"post_id": post.get("id")}
            record.update(apartment.to_dict())
            apartments.append(record)

    print(f"Kept {len(apartments)} apartment listings, skipped {len(posts) - len(apartments)}.")
    return apartments


def save_to_csv(apartments, csv_path):
    Path(csv_path).parent.mkdir(parents=True, exist_ok=True)
    fieldnames = ["post_id"] + list(Apartment().to_dict().keys())
    # utf-8-sig so Hebrew shows correctly when the file is opened in Excel.
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(apartments)


def save_to_json(apartments, json_path):
    Path(json_path).parent.mkdir(parents=True, exist_ok=True)
    with open(json_path, "w", encoding="utf-8") as file:
        json.dump(apartments, file, ensure_ascii=False, indent=2)
