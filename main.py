"""
Real-estate data project: collect apartment-for-rent posts and clean them.

To use a Facebook group, paste its link into GROUP_URL below and run this file.
Leave GROUP_URL empty to run on the sample posts instead.

Every run saves the posts and apartments to a database (see database.py) and
only cleans posts it hasn't seen before.

From the terminal you can also run:
    python main.py --group https://www.facebook.com/groups/...   # scrape a group
    python main.py --posts output/raw_posts.json                 # load posts you already collected
    python main.py --reparse                                     # re-clean every post in the database
"""

import argparse

import database
from data_cleaner import clean_apartments_data, load_posts, save_to_csv, save_to_json

GROUP_URL = ""  # paste a Facebook group link here, e.g. "https://www.facebook.com/groups/333022240594651/"
SCROLLS = 10  # more scrolls = more posts (and a slower run)

SAMPLE_POSTS = "sample_data/sample_posts.json"
RAW_POSTS_JSON = "output/raw_posts.json"
OUTPUT_CSV = "output/apartments.csv"
OUTPUT_JSON = "output/apartments.json"


def main():
    parser = argparse.ArgumentParser(description="Clean apartment-for-rent posts into structured data.")
    parser.add_argument("--group", default=GROUP_URL, help="Facebook group URL to scrape")
    parser.add_argument("--scrolls", type=int, default=SCROLLS, help="How many times to scroll the group")
    parser.add_argument("--posts", default=SAMPLE_POSTS, help="JSON file with posts, used when no group is given")
    parser.add_argument("--reparse", action="store_true",
                        help="Re-clean every post already in the database (after improving the parser)")
    args = parser.parse_args()

    print("--- Starting real-estate data pipeline ---")
    engine = database.connect()
    print(f"Database: {database.describe(engine)}")

    if args.reparse:
        posts = database.load_raw_posts(engine)
        print(f"Re-cleaning all {len(posts)} posts in the database")
        apartments = clean_apartments_data(posts)
        database.save_apartments(engine, apartments)
        export(apartments)
        print_summary(engine)
        return

    # Stage 0: collect posts
    if args.group:
        from facebook_data import scrape_facebook_group  # imported here so Selenium is only needed for scraping
        print(f"Collecting posts from {args.group}")
        posts = scrape_facebook_group(args.group, scrolls=args.scrolls)
        save_to_json(posts, RAW_POSTS_JSON)
        print(f"Saved {len(posts)} raw posts to {RAW_POSTS_JSON}")
    else:
        print(f"No group link given, using {args.posts}")
        posts = load_posts(args.posts)

    # Stage 1: save the raw posts and keep only the ones we haven't seen before
    run_id = database.start_run(engine, args.group or args.posts)
    new_posts = database.save_raw_posts(engine, posts, group_url=args.group or None)
    print(f"{len(new_posts)} of {len(posts)} posts are new")

    # Stage 2: clean the new posts into apartment data and save them
    apartments = clean_apartments_data(new_posts)
    for apartment in apartments:
        print(apartment)
    database.save_apartments(engine, apartments)
    database.finish_run(engine, run_id, len(posts), len(new_posts), len(apartments))

    export(apartments)
    print_summary(engine)


def export(apartments):
    """Also write this run's apartments to CSV and JSON, handy for a quick look in Excel."""
    save_to_csv(apartments, OUTPUT_CSV)
    save_to_json(apartments, OUTPUT_JSON)
    print(f"Saved this run's apartments to {OUTPUT_CSV} and {OUTPUT_JSON}")


def print_summary(engine):
    counts = database.count_rows(engine)
    print(f"Database now holds {counts['raw_posts']} posts and {counts['apartments']} apartments "
          f"from {counts['scrape_runs']} runs.")
    print("--- Done ---")


if __name__ == "__main__":
    main()
