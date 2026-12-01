"""
Real-estate data project: collect apartment-for-rent posts and clean them.

Put the Facebook groups to collect in groups.txt and the Yad2 searches in
yad2.txt, one link per line, and run this file. Without either file it runs on
the sample posts instead.

Every run saves the posts and apartments to a database (see database.py) and
only cleans posts it hasn't seen before.

From the terminal you can also run:
    python main.py --group https://www.facebook.com/groups/...   # scrape just this group
    python main.py --yad2-only                                   # scrape just the Yad2 searches in yad2.txt
    python main.py --yad2-search "https://www.yad2.co.il/realestate/rent?city=5000"  # just this Yad2 search
    python main.py --posts output/raw_posts.json                 # load posts you already collected
    python main.py --reparse                                     # re-clean every post in the database
    python main.py --quality                                     # data quality report (duplicates, missing fields, odd values)
    python main.py --stats                                       # typical rents by rooms, neighborhood, broker and day
    python main.py --train-model                                 # train the rent prediction model and find good deals
    python main.py --alerts                                      # send Telegram alerts now, without scraping
    python main.py --bot                                         # answer the Telegram bot right away (Ctrl+C stops)

After each run, new apartments that match someone's search are sent on Telegram
(see alerts.py; needs TELEGRAM_BOT_TOKEN in .env).
"""

import argparse
import random
import sys
import time
from datetime import datetime
from pathlib import Path

import alerts
import database
import rent_model
import yad2_data
from data_cleaner import clean_apartments_data, load_posts, save_to_csv, save_to_json

GROUPS_FILE = "groups.txt"
YAD2_FILE = "yad2.txt"
MAX_SCROLLS = 30  # upper limit per group; it stops earlier once it reaches posts it already has
# A scheduled run first waits a random 0-20 minutes, so Facebook doesn't see a visit at exactly 9:00:00 every day.
SCHEDULED_START_DELAY_MINUTES = 20

SAMPLE_POSTS = "sample_data/sample_posts.json"
RAW_POSTS_JSON = "output/raw_posts.json"
OUTPUT_CSV = "output/apartments.csv"
OUTPUT_JSON = "output/apartments.json"


def read_groups(path=GROUPS_FILE):
    """Links from groups.txt (or yad2.txt): one per line, lines starting with # are skipped."""
    if not Path(path).exists():
        return []
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.strip().startswith("#")]


def main():
    parser = argparse.ArgumentParser(description="Clean apartment-for-rent posts into structured data.")
    parser.add_argument("--group", help="Facebook group URL to scrape (instead of the groups in groups.txt)")
    parser.add_argument("--scrolls", type=int, default=MAX_SCROLLS, help="Most times to scroll each group")
    parser.add_argument("--yad2-only", action="store_true",
                        help=f"Only collect the Yad2 searches in {YAD2_FILE}, not the Facebook groups")
    parser.add_argument("--yad2-search", help="Yad2 search link to collect (instead of the searches in yad2.txt)")
    parser.add_argument("--pages", type=int, default=yad2_data.PAGES_PER_SEARCH,
                        help="How many result pages to read from each Yad2 search")
    parser.add_argument("--posts", default=SAMPLE_POSTS, help="JSON file with posts, used when there are no groups")
    parser.add_argument("--reparse", action="store_true",
                        help="Re-clean every post already in the database (after improving the parser)")
    parser.add_argument("--quality", action="store_true",
                        help="Print a data quality report from the SQL views and exit")
    parser.add_argument("--stats", action="store_true",
                        help="Print rent statistics from the SQL views and exit")
    parser.add_argument("--train-model", action="store_true",
                        help="Train and compare rent prediction models, save good-find scores, then exit")
    parser.add_argument("--alerts", action="store_true",
                        help="Read the Telegram bot's messages and send matching apartments, then exit")
    parser.add_argument("--bot", action="store_true",
                        help="Keep answering the Telegram bot right away, until Ctrl+C")
    args = parser.parse_args()

    print(f"--- Starting real-estate data pipeline, {datetime.now():%Y-%m-%d %H:%M} ---")
    engine = database.connect()
    print(f"Database: {database.describe(engine)}")

    if args.quality:
        print_quality_report(engine)
        return

    if args.stats:
        print_rent_statistics(engine)
        return

    if args.train_model:
        rent_model.run(engine)
        return

    if args.alerts:
        alerts.run_once(engine)
        return

    if args.bot:
        alerts.run_bot(engine)
        return

    if args.reparse:
        posts = database.load_raw_posts(engine)
        print(f"Re-cleaning all {len(posts)} posts in the database")
        apartments = clean_apartments_data(posts)
        database.save_image_texts(engine, posts)
        database.save_apartments(engine, apartments)
        kept = {str(apartment["post_id"]) for apartment in apartments}
        removed = database.delete_apartments(engine, [post["id"] for post in posts if str(post["id"]) not in kept])
        if removed:
            print(f"Removed {removed} old apartment records whose posts are no longer apartments")
        export(apartments)
        print_summary(engine)
        return

    groups, searches = choose_sources(args)
    scraping = bool(groups or searches)
    if scraping:
        if not sys.stdin.isatty():  # started by the schedule, not by hand
            delay = random.uniform(0, SCHEDULED_START_DELAY_MINUTES * 60)
            print(f"Scheduled run: waiting {delay / 60:.0f} minutes before opening Chrome")
            time.sleep(delay)
        batches = collect(engine, groups, searches, args)
    else:
        print(f"No groups in {GROUPS_FILE} or searches in {YAD2_FILE}, using {args.posts}")
        batches = [(args.posts, load_posts(args.posts), None, None)]

    all_posts, all_apartments = [], []
    for source, posts, error, caught_up in batches:
        apartments = process(engine, source, posts, error, is_group=scraping, caught_up=caught_up)
        all_posts.extend(posts)
        all_apartments.extend(apartments)

    if scraping:
        save_to_json(all_posts, RAW_POSTS_JSON)
    export(all_apartments)
    alerts.run_once(engine)
    print_summary(engine)


def choose_sources(args):
    """The Facebook groups and Yad2 searches this run collects."""
    if args.group or args.yad2_search:
        return [args.group] if args.group else [], [args.yad2_search] if args.yad2_search else []
    groups = [] if args.yad2_only else read_groups(GROUPS_FILE)
    return groups, read_groups(YAD2_FILE)


def collect(engine, groups, searches, args):
    """Facebook groups first, then Yad2 searches. Yields one (source, posts, error, caught_up) per link."""
    if groups:
        from facebook_data import scrape_groups  # imported here so Selenium is only needed for scraping
        print(f"Collecting from {len(groups)} Facebook group(s)")
        yield from scrape_groups(groups, max_scrolls=args.scrolls, known_ids=database.known_post_ids(engine),
                                 visited_groups=database.visited_groups(engine))
    if searches:
        print(f"\nCollecting from {len(searches)} Yad2 search(es)")
        yield from yad2_data.scrape_searches(searches, pages=args.pages)


def process(engine, source, posts, error=None, is_group=True, caught_up=None):
    """Save one group's posts, clean the new ones, and record the run."""
    run_id = database.start_run(engine, source)
    if error:
        database.finish_run(engine, run_id, 0, 0, 0, error=error)
        return []

    # Save the raw posts and keep only the ones we haven't seen before
    new_posts = database.save_raw_posts(engine, posts, group_url=source if is_group else None)
    print(f"{len(new_posts)} of {len(posts)} posts are new")

    # Clean the new posts into apartment data and save them
    apartments = clean_apartments_data(new_posts)
    database.save_image_texts(engine, new_posts)
    for apartment in apartments:
        print(apartment)
    database.save_apartments(engine, apartments)
    database.finish_run(engine, run_id, len(posts), len(new_posts), len(apartments), caught_up=caught_up)
    if caught_up is False:
        print("Note: hit the scroll limit before reaching posts from the last run, some posts may be missed.")
    return apartments


def export(apartments):
    """Also write this run's apartments to CSV and JSON, handy for a quick look in Excel."""
    save_to_csv(apartments, OUTPUT_CSV)
    save_to_json(apartments, OUTPUT_JSON)
    print(f"Saved this run's apartments to {OUTPUT_CSV} and {OUTPUT_JSON}")


def print_summary(engine):
    counts = database.count_rows(engine)
    sites = ", ".join(f"{count} from {site}" for site, count in sorted(counts["posts_by_site"].items()))
    print(f"Database now holds {counts['raw_posts']} posts ({sites or 'none yet'}) and {counts['apartments']} "
          f"apartments ({counts['apartments_unique']} without duplicates) from {counts['scrape_runs']} runs.")
    print("--- Done ---")


def print_quality_report(engine):
    """Print what the quality views in sql/views/ found."""
    counts = database.count_rows(engine)
    print(f"\nDuplicates: {counts['apartments']} apartments, {counts['apartments_unique']} unique "
          f"({counts['apartments'] - counts['apartments_unique']} were posted more than once)")

    [coverage] = database.query_view(engine, "quality_field_coverage")
    print("\nHow often each field was found:")
    for column, value in coverage.items():
        if column.endswith("_pct"):
            print(f"  {column[:-4]:<13}{value or 0:>6}%")

    issues = database.query_view(engine, "quality_issues")
    print(f"\nValues that look wrong: {len(issues)}")
    for issue in issues:
        print(f"  post {issue['post_id']}: {issue['issue']} ({issue['value']})")

    print("\nBy day (posts first seen, apartments found, % with a price):")
    for day in sorted(database.query_view(engine, "quality_by_day"), key=lambda row: str(row["day"])):
        print(f"  {day['day']}  {day['posts']:>4}  {day['apartments']:>4}  {day['price_found_pct'] or 0:>5}%")


def _shekels(value):
    return f"{int(value):,} ₪" if value is not None else "-"


def print_rent_statistics(engine):
    """Print the rent statistics views (sql/views/rent_*.sql). Prices are medians."""
    base = database.query_view(engine, "rent_base")
    print(f"\nBased on {len(base)} whole apartments with a price "
          "(each counted once, rooms in shared flats, sublets and odd values left out).")

    print("\nBy rooms (apartments, typical rent, average rent per m²):")
    for row in sorted(database.query_view(engine, "rent_by_rooms"), key=lambda row: float(row["rooms"])):
        print(f"  {float(row['rooms']):>4g} rooms  {row['listings']:>4}  {_shekels(row['median_price']):>9}"
              f"  {_shekels(row['avg_price_per_sqm']):>7}")

    print("\nBy neighborhood, most apartments first (apartments, typical rent, average rooms, rent per m²):")
    neighborhoods = sorted(database.query_view(engine, "rent_by_neighborhood"), key=lambda row: -row["listings"])
    for row in neighborhoods:
        place = f"{row['neighborhood']}, {row['city'] or '?'}"
        print(f"  {place:<28}{row['listings']:>4}  {_shekels(row['median_price']):>9}"
              f"  {float(row['avg_rooms'] or 0):>4}  {_shekels(row['avg_price_per_sqm']):>7}")

    print("\nBroker or not, by rooms (apartments, typical rent):")
    for row in sorted(database.query_view(engine, "rent_by_broker"), key=lambda row: (float(row["rooms"]), row["broker"])):
        print(f"  {float(row['rooms']):>4g} rooms  {row['broker']:<10}{row['listings']:>4}  {_shekels(row['median_price']):>9}")

    print("\nBy day first posted (apartments, typical rent):")
    for row in sorted(database.query_view(engine, "rent_by_day"), key=lambda row: str(row["day"])):
        print(f"  {row['day']}  {row['listings']:>4}  {_shekels(row['median_price']):>9}")


if __name__ == "__main__":
    main()
