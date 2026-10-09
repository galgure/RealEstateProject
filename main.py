"""
Real-estate data project: collect apartment-for-rent posts and clean them.

Run on the sample posts (no Facebook login needed):
    python main.py

Run on a Facebook group (opens Chrome, you log in manually):
    python main.py --group https://www.facebook.com/groups/333022240594651/
"""

import argparse

from data_cleaner import clean_apartments_data, load_posts, save_to_csv, save_to_json

SAMPLE_POSTS = "sample_data/sample_posts.json"
OUTPUT_CSV = "output/apartments.csv"
OUTPUT_JSON = "output/apartments.json"


def main():
    parser = argparse.ArgumentParser(description="Clean apartment-for-rent posts into structured data.")
    parser.add_argument("--group", help="Facebook group URL to scrape instead of the sample posts")
    parser.add_argument("--posts", default=SAMPLE_POSTS, help="JSON file with posts (default: sample posts)")
    args = parser.parse_args()

    print("--- Starting real-estate data pipeline ---")

    # Stage 0: collect posts
    if args.group:
        from facebook_data import scrape_facebook_group  # imported here so Selenium is only needed for scraping
        posts = scrape_facebook_group(args.group)
    else:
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
