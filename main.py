"""
Real-estate data project: collect apartment-for-rent posts and clean them.

To use a Facebook group, paste its link into GROUP_URL below and run this file.
Leave GROUP_URL empty to run on the sample posts instead.

From the terminal you can also run:
    python main.py --group https://www.facebook.com/groups/...   # scrape a group
    python main.py --posts output/raw_posts.json                 # re-clean posts you already collected
"""

import argparse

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
    args = parser.parse_args()

    print("--- Starting real-estate data pipeline ---")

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

    # Stage 1: clean the posts into raw apartment data
    apartments = clean_apartments_data(posts)
    for apartment in apartments:
        print(apartment)

    save_to_csv(apartments, OUTPUT_CSV)
    save_to_json(apartments, OUTPUT_JSON)
    print(f"Saved results to {OUTPUT_CSV} and {OUTPUT_JSON}")

    # Next stages (planned): add Yad2 data, save to a cloud database, analyze prices.

    print("--- Done ---")


if __name__ == "__main__":
    main()
