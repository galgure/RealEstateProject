# Project details

The full technical reference for [RealEstateProject](../README.md): how the
data is stored, the SQL views, the dashboard, the Telegram bot, every command,
and how the scheduled runs work. The main README has the short version.

## Regex vs AI extraction: how it works

Both parsers return the same `Apartment` record, so the rest of the pipeline
doesn't care which one made a row (the `apartments.parser` column says).

**The answer key.** [`tests/golden_posts.json`](../tests/golden_posts.json) holds
100 real posts (phone numbers masked): 60 picked at random and 40 hard ones
(posts the quality checks flag, rooms in shared flats, sublets, posts the regex
skipped). The correct value of every field was written by reading each post;
`null` where the post doesn't say.

**The AI parser** ([`parsing/ai_parser.py`](../parsing/ai_parser.py)):

1. *Instructions* that turn the regex parser's known mistakes into rules ("a date like 1.11.2026 is never a price", "a price per roommate is not the rent", "ignore streets mentioned as nearby"), plus four solved examples that are not in the test set.
2. *Structured output:* the API is given a JSON schema, so every answer has exactly the expected fields and types.
3. *Checks after the answer:* out-of-range values are dropped, place names are matched to reference lists, and the phone number comes from the regex (the model never sees it: phones, e-mails and links are masked before sending).
4. *Caching and versioning:* every answer is stored in `ai_extractions` with its prompt version and model. Re-running costs nothing until the instructions change; if a call fails, that post falls back to the regex parser.

**Results** ([`analysis/evaluate.py`](../analysis/evaluate.py), full output in [`evaluation/results.md`](../evaluation/results.md)):

| field | regex | Claude Opus 5.5 | Claude Haiku 5.5 |
|---|---|---|---|
| listing type (apartment / room / sublet / not a listing) | 78% | **96%** | 95% |
| price | 96% | **98%** | **98%** |
| rooms | 89% | **97%** | 94% |
| size (m²) | 84% | **98%** | **98%** |
| floor | 90% | **98%** | 94% |
| city | 88% | **94%** | 87% |
| neighborhood | 85% | **93%** | 89% |
| street | 65% | **93%** | 92% |
| house number | 89% | **98%** | **98%** |
| entry date | 83% | **97%** | **97%** |
| broker | 87% | **98%** | **98%** |
| features (parking, balcony...) | 62% | **84%** | 78% |
| **all fields** | **83%** | **95%** | **93%** |
| wrong values (worse than missing) | 106 | **22** | 46 |

The AI cuts wrong values by 4-5x: the regex parser confused rooms in shared
flats with whole apartments, took the balcony size as the apartment size, and
picked up the agency's office address as the street. The small model
(Haiku) gets most of the gain at a much lower cost, so it is the
practical choice for the scheduled runs; Opus is the most accurate.

```bash
python analysis/evaluate.py                        # regex baseline (free)
python analysis/evaluate.py --parser both --save   # regex vs AI side by side
python main.py --reparse --parser ai      # re-clean the whole history with the AI parser
```

`analysis/evaluate.py` saves the AI answers in `evaluation/ai_answers.json`, so a
re-run of the scores is free and needs no API key.

## How the data is stored

Every run saves to a PostgreSQL database in the cloud ([Neon](https://neon.tech)),
or to a local SQLite file when no database is set up.

```
Facebook group ──► raw_posts ──► parser ─────────► apartments
Yad2 search ─────► (as scraped,  Yad2's own fields  (clean fields)
                    site column)
                        └──── scrape_runs (one row per run)
```

| Table | What's in it |
|---|---|
| `raw_posts` | Every post exactly as scraped, with its `site` (`facebook` or `yad2`), Yad2's original JSON in `data`, and when it was first and last seen |
| `apartments` | The clean details parsed from each post, and which parser made them |
| `ai_extractions` | Every answer the AI model gave, by prompt version and model (the cache) |
| `scrape_runs` | When each run happened, how many posts it found and how many were new |
| `alert_filters`, `sent_alerts` | Each Telegram chat's search, and which apartments were already sent to it |

- **Only new posts are processed.** Posts are matched by their Facebook id, so
  running again doesn't create duplicates.
- **Raw posts are kept.** After improving the parser, `python main.py --reparse`
  re-cleans the whole history without scraping again.

### Duplicates and data quality (in SQL)

The same apartment is often posted in several groups, or posted again a few
days later with a new post id. Instead of deleting rows, SQL views in
[`db/sql/views/`](../db/sql/views) build cleaned-up versions on top of the tables, so
the raw data is never lost and the rules can be changed at any time:

| View | What it shows |
|---|---|
| `apartments_unique` | One row per apartment: posts with the same price and rooms and the same street and house number (or, without an address, the same phone, or else the same text) count as one. The address rule is what matches a Yad2 listing to the same flat posted on Facebook. Adds `times_posted` and when it was first and last seen. |
| `quality_field_coverage` | How often the parser found each field, in percent |
| `quality_issues` | Values that are probably wrong (price, rooms, size or floor out of range) |
| `quality_by_day` | Posts per day, how many became apartments, and how many had a price |

The views are rebuilt every time the pipeline opens the database. To see them:

```bash
python main.py --quality
```

or query them directly in the Neon SQL Editor (`SELECT * FROM apartments_unique`).
[`db/sql/checks/find_duplicates.sql`](../db/sql/checks/find_duplicates.sql) lists the
apartments that were posted more than once.

### Rent statistics (in SQL)

More views answer the questions people searching for a flat actually ask.
They use only `rent_base`: each apartment once, whole apartments only (the
parser tags rooms in shared flats and sublets, which cost much less), with a
price, and without the values `quality_issues` flags.

| View | What it shows |
|---|---|
| `rent_by_rooms` | Typical (median) rent and average rent per m² for each number of rooms |
| `rent_by_neighborhood` | Typical rent, average rooms and rent per m² in each neighborhood |
| `rent_by_broker` | Typical rent with a broker, without one, or not said, for each number of rooms |
| `rent_by_day` | Apartments first posted each day and their typical rent |

Prices are medians, not averages, so a few luxury flats don't pull them up.
SQLite has no median function, so the views compute it with window functions
(`ROW_NUMBER()` and `COUNT(*) OVER`), which works the same on PostgreSQL.
Groups with fewer than 3 apartments are left out.

```bash
python main.py --stats
```

## Dashboard

![Rent by neighborhood](dashboard-neighborhoods.png)

```bash
streamlit run dashboard/app.py
```

[`dashboard/app.py`](../dashboard/app.py) is a [Streamlit](https://streamlit.io) page built
on the rent views above: typical rent and rent per m² by number of rooms, rent
by neighborhood, broker vs. no broker, and new apartments each day. It reads
the same database as the pipeline, so it shows whatever has been collected.

## Telegram alerts

Get a Telegram message when a new apartment matches your search.

1. In Telegram, talk to **@BotFather**, send `/newbot`, and pick a name. It
   gives you a token.
2. Put it in `.env`: `TELEGRAM_BOT_TOKEN=123456:ABC...` (`.env` is not in git).
3. Run `python main.py --bot`, open your bot in Telegram and send `/start`.
   Then set your search:

| Command | Meaning |
|---|---|
| `/price 6500` | highest rent in ₪ |
| `/rooms 2-3` | number of rooms (or `/rooms 3`) |
| `/area פלורנטין, לב העיר` | neighborhoods or cities |
| `/need parking, elevator` | must have all of these |
| `/nobroker on` | only apartments without a broker |
| `/find` | done: send the matches now, and new ones after every run |
| `/show`, `/stop` | see the search, pause the alerts |

Send `off` to clear one, e.g. `/price off`. Nothing is sent until `/find`.
The whole search also fits in one message, one command per line:

```
/price 7000
/rooms 2-3
/area לב העיר
/find
```

Press Ctrl+C to stop `--bot`.

After that, nothing else needs to run. Every pipeline run, before sending
alerts, reads the messages sent to the bot since the last run (Telegram keeps
them for 24 hours), saves each chat's search in the `alert_filters` table and
answers. Then it checks the apartments first posted in the last two days
against every search and sends the ones that weren't sent yet (`sent_alerts`
remembers them). Like the statistics, alerts use the `rent_base` view, so a
repost of the same flat doesn't alert twice, and rooms in shared flats,
sublets and flagged values are left out. Since the scraper runs three times a
day, an alert arrives at the next run.

Posts include phone numbers, so to keep the bot to yourself, set
`TELEGRAM_ALLOWED_CHATS` in `.env` to your chat id (the bot shows it on `/start`).

## Project structure

The folders follow the steps of the pipeline: collect, parse, store, analyze, show.

| File | What it does |
|---|---|
| `main.py` | Runs the pipeline: collect posts, save them, clean the new ones, save the apartments |
| **`scrapers/`** | **Collecting the posts** |
| `scrapers/facebook_data.py` | Collects post text and photo links from a Facebook group with Selenium |
| `scrapers/yad2_data.py` | Collects Yad2 listings from the JSON inside each results page, and copies their fields into apartments |
| **`parsing/`** | **Turning a post into an apartment record** |
| `parsing/data_cleaner.py` | Stage 1: turns posts (text + images) into apartment records |
| `parsing/apartment_parser.py` | The regex parser: extracts each field (price, rooms, floor...) from Hebrew text |
| `parsing/ai_parser.py` | The AI parser: the same fields with Claude, schema-constrained, validated and cached |
| `parsing/image_reader.py` | OCR for images, with a fix for numbers Hebrew OCR gets wrong |
| `parsing/reference_data/` | Lists of Tel Aviv streets and neighborhoods used to recognize places in posts |
| **`db/`** | **Storage** |
| `db/database.py` | The database tables and saving/loading (PostgreSQL on Neon, or local SQLite) |
| `db/sql/views/` | SQL views that remove duplicate apartments, check data quality and compute rent statistics |
| **`analysis/`** | **Reports and measurements** |
| `analysis/reports.py` | The data quality report (`--quality`) and rent statistics (`--stats`) |
| `analysis/evaluate.py` | Scores a parser field by field against the hand-checked posts |
| `evaluation/` | The saved scores and the cached AI answers |
| **`dashboard/`** | `dashboard/app.py`: the Streamlit dashboard of rents |
| **`bot/`** | `bot/alerts.py`: the Telegram bot that reads people's searches and sends matching new apartments |
| `scripts/` | Mac schedule (`schedule_mac.sh`) and one-off helpers such as `make_golden_set.py` |
| `sample_data/` | Sample posts and flyer images to run without Facebook |
| `tests/` | Pytest tests for every stage |

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# OCR engine with Hebrew (Mac)
brew install tesseract tesseract-lang
```

To save to Neon, copy `.env.example` to `.env` and paste your Neon connection
string after `DATABASE_URL=`. `.env` is ignored by git, so the password stays
on your computer. Without it, data goes to `output/apartments.db`.

For the AI parser, also add `ANTHROPIC_API_KEY=` (from platform.claude.com) to
`.env`. Without it everything else works with the regex parser.

## Run

To collect from Facebook groups, copy `groups.example.txt` to `groups.txt` and
put one group link per line. Then run `python main.py`. Chrome opens; the first
time, log in to Facebook in that window and press Enter in the terminal. The
login is saved in `.chrome_profile/` (ignored by git), so later runs skip this
step.

Each group is sorted by new posts, and scrolling stops as soon as it reaches
posts saved in an earlier run, so repeat runs are quick. The first visit to a
new group only collects its recent posts (10 scrolls). Each run records in
`scrape_runs.caught_up` whether it reached the posts from the previous run,
which shows whether running three times a day is often enough. If one group fails,
the others still run, and the failure is recorded in `scrape_runs`.

To also collect from Yad2, copy `yad2.example.txt` to `yad2.txt` and put one
Yad2 search link per line (search on yad2.co.il, then copy the address bar).
Each run reads the first 3 result pages of each search, with a pause between
pages. Yad2 listings already have separate fields (price, rooms, size, floor,
street), so they skip the Hebrew parser and OCR. If Yad2 shows its "are you a
robot?" check, a run started by hand waits for you to solve it in Chrome. The
last page read is saved to `output/last_yad2_page.html` for debugging.

```bash
python main.py                               # collect groups.txt and yad2.txt (or the sample posts)
python main.py --group <group-url>           # collect just this one group
python main.py --yad2-only                   # collect just the Yad2 searches in yad2.txt
python main.py --yad2-search <search-url>    # collect just this one Yad2 search
python main.py --posts output/raw_posts.json # load posts collected earlier
python main.py --reparse                     # re-clean every post in the database
python main.py --reparse --parser ai         # the same with the AI parser (set PARSER=ai in .env to make it the default)
python analysis/evaluate.py --parser both             # score regex vs AI on the hand-checked posts
python main.py --quality                     # data quality report: duplicates, missing fields, odd values
python main.py --stats                       # typical rents by rooms, neighborhood, broker and day
python main.py --alerts                      # send Telegram alerts now, without scraping
python main.py --bot                         # answer the Telegram bot right away (Ctrl+C stops)
streamlit run dashboard/app.py                   # the dashboard, in the browser
pytest                                       # run the tests
```

Besides the database, each run also writes its new apartments to
`output/apartments.csv` and `output/apartments.json` for a quick look.

Tests run automatically on GitHub Actions on every push, against both SQLite
and a real PostgreSQL database.

## Running on a schedule

```bash
bash scripts/schedule_mac.sh install     # run automatically at 9:00, 15:00 and 21:00
bash scripts/schedule_mac.sh run-now     # run once now, to test
bash scripts/schedule_mac.sh status      # is it on, and the last lines of the log
bash scripts/schedule_mac.sh uninstall   # turn it off
```

This uses launchd, the scheduler built into macOS, and writes to
`logs/pipeline.log`. To keep the account safe, a scheduled run starts at a
random time within 20 minutes of the hour, waits 30 to 90 seconds between
groups, and stops scrolling as soon as it reaches posts it already has.
While it runs, `caffeinate` keeps the Mac from going to sleep. For a long run
by hand, use `caffeinate -i python main.py` for the same effect. The scraper runs on the Mac rather than in the cloud
because it needs a logged-in Facebook session in Chrome, which a cloud server
doesn't have (and Facebook blocks logins from data centers). The data itself
goes to the cloud database, so everything after collection can run anywhere.

