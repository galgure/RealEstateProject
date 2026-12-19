"""
Pick posts from the database for the hand-checked answer key (tests/golden_posts.json).

Run once, on the Mac (it reads the Neon database from .env):
    python scripts/make_golden_set.py

It writes output/golden_candidates.json with about 100 Facebook posts:
- 60 picked at random (the same 60 every time, the random seed is fixed),
- 40 "hard" ones: posts the quality report flags, rooms in shared flats, sublets,
  posts with no broker answer, and posts the regex parser skipped.

Phone numbers, e-mails and links are masked, because the answer key goes into the
repository. Each post comes with the regex parser's answer filled in as "expected",
so labeling means reading the post and fixing what's wrong, not typing everything.
"""

import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db import database  # noqa: E402
from parsing.ai_parser import mask_private_details  # noqa: E402
from parsing.data_cleaner import clean_post  # noqa: E402

OUTPUT = Path("output/golden_candidates.json")
RANDOM_POSTS = 60
HARD_POSTS = 40
SEED = 2026


def main():
    engine = database.connect()
    posts = [post for post in database.load_raw_posts(engine) if post["site"] != "yad2" and post["text"].strip()]
    print(f"{len(posts)} Facebook posts in the database")

    rows = {row["post_id"]: row for row in database.query_view(engine, "apartments")} if posts else {}
    flagged = {str(issue["post_id"]) for issue in database.query_view(engine, "quality_issues")}
    random.seed(SEED)

    # Only one copy of a reposted flat, so the key isn't full of the same post.
    seen_texts, unique_posts = set(), []
    for post in posts:
        if post["text"] not in seen_texts:
            seen_texts.add(post["text"])
            unique_posts.append(post)

    def kind(post):
        row = rows.get(str(post["id"]))
        if str(post["id"]) in flagged:
            return "flagged"
        if row is None:
            return "skipped"
        if row.get("listing_type") in ("room", "sublet"):
            return row["listing_type"]
        if row.get("broker") is None:
            return "broker unknown"
        return "ordinary"

    by_kind = {}
    for post in unique_posts:
        by_kind.setdefault(kind(post), []).append(post)
    print({name: len(group) for name, group in by_kind.items()})

    chosen = []
    hard_quota = {"flagged": 12, "skipped": 10, "room": 7, "sublet": 4, "broker unknown": 7}
    for name, quota in hard_quota.items():
        group = by_kind.get(name, [])
        chosen += random.sample(group, min(quota, len(group)))
    left = [post for post in unique_posts if post not in chosen]
    chosen += random.sample(left, min(RANDOM_POSTS + HARD_POSTS - len(chosen), len(left)))

    candidates = []
    for post in chosen:
        # Old Facebook image links expire, so only the OCR text saved earlier is used.
        apartment = clean_post({**post, "image_text": post.get("image_text") or ""})
        expected = apartment.to_dict() if apartment else {"listing_type": "not_a_listing"}
        for key in ("phone", "source", "parser"):
            expected.pop(key, None)
        candidates.append({
            "post_id": str(post["id"]),
            "kind": kind(post),
            "text": mask_private_details(post["text"]),
            "image_text": mask_private_details(post.get("image_text") or ""),
            "expected": expected,
            "checked": False,
        })

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(candidates, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Saved {len(candidates)} posts to {OUTPUT}")


if __name__ == "__main__":
    main()
