# Tel Aviv Rentals: a data pipeline from Facebook groups and Yad2

![Tests](https://github.com/galgure/RealEstateProject/actions/workflows/tests.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.12-blue)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Neon-336791)

An end-to-end data pipeline that collects apartment-for-rent posts (free
Hebrew text and photos of flyers) from Facebook groups and Yad2, stores them
in PostgreSQL in a raw and a clean layer, extracts structured fields, and
serves rent statistics, a dashboard and Telegram alerts.

**In numbers:** 7,200+ posts collected over 9 weeks (Oct–Dec 2026), 3 times
a day · 6,000 listings reduced to 4,034 unique apartments after deduplication ·
price found in 90% of listings · extraction accuracy measured on 100
hand-labeled posts: **83% (regex) → 95% (LLM)** · 130+ tests in CI.

![Dashboard](docs/dashboard.png)

## Architecture

```mermaid
flowchart LR
    FB[Facebook groups<br/>Selenium + OCR] --> RAW[(raw_posts<br/>raw layer)]
    Y2[Yad2 listings] --> RAW
    RAW --> P{Parser<br/>regex or LLM}
    P --> APT[(apartments<br/>clean layer)]
    APT --> V[SQL views<br/>dedup · quality · median rents]
    V --> D[Streamlit dashboard]
    V --> T[Telegram alerts]
```

- **Ingestion:** a Selenium scraper and a Yad2 collector run on a schedule (launchd), incrementally: only posts not seen before are processed.
- **Storage:** PostgreSQL on Neon (SQLite locally and in tests). Every post is kept as scraped, so a parser change re-processes the whole history without scraping again.
- **Transformation:** a Hebrew regex parser with OCR, or an LLM with schema-constrained output. Both produce the same record.
- **Modeling in SQL:** views remove duplicates across groups and sources, flag suspicious values and compute median rents with window functions.
- **Serving:** a Streamlit dashboard and a Telegram bot.

## Measuring the extraction

Posts have no fixed format: prices sit next to dates and phone numbers, and
details are often only in a photo. To know how good the extraction is, I
labeled 100 real posts by hand (60 random, 40 hard cases) and scored each
parser field by field.

| | Regex parser | LLM (Claude Haiku) | LLM (Claude Opus) |
|---|---|---|---|
| Fields correct | 83% | 93% | **95%** |
| Wrong values (worse than missing) | 106 | 46 | **22** |

The LLM is used only for this step: phone numbers are masked before sending,
answers are validated with the same range checks, and every answer is cached
by prompt version and model. Per-field results are in
[`evaluation/results.md`](evaluation/results.md).

## Tech stack

Python 3.12 · SQLAlchemy · PostgreSQL (Neon) · SQLite · Selenium · Tesseract OCR ·
Anthropic API · Streamlit · pytest · GitHub Actions

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
brew install tesseract tesseract-lang   # OCR with Hebrew (Mac)

python main.py          # runs on the sample posts in sample_data/ (no Facebook needed)
python main.py --stats  # median rents by rooms, neighborhood and broker
streamlit run dashboard/app.py
pytest
```

Without a `.env` file everything runs locally on SQLite. To use PostgreSQL,
copy `.env.example` to `.env` and set `DATABASE_URL`.

## Project structure

```
main.py        runs the pipeline (all commands start here)
scrapers/      collect posts: Facebook groups and Yad2
parsing/       turn a post into an apartment: regex parser, LLM parser, OCR
db/            database code and the SQL views
analysis/      quality report, rent statistics, parser evaluation
dashboard/     Streamlit dashboard
bot/           Telegram alerts
tests/         pytest tests for every stage
```

More detail on each file in [docs/DETAILS.md](docs/DETAILS.md#project-structure).

## Design decisions

- **Raw layer kept forever.** Parsing improves over time; keeping the raw posts means re-running the parser, not the scraper.
- **Views instead of deleting duplicates.** The same flat is posted in several groups and on Yad2. A view matches them (by address, then phone, then text), so no data is lost and the rule can change.
- **Medians, not averages.** A few luxury flats would pull an average up. SQLite has no median function, so it is computed with window functions that run on both databases.
- **Scraping runs only on my laptop, small and slow.** It needs a logged-in browser, and runs are kept to 3 a day with random delays. CI only runs tests.

## Why I built this

When I was looking for an apartment, the listings were scattered across many
different Facebook groups. You had to stay glued to your phone, because a good
flat gets hundreds of replies within minutes. So I started building a tool
that collects them into one place.

It turned out to be hard in two ways. Facebook actively limits automated
access, so the scraper has to run slowly and carefully. And the posts follow
no template: they are messy, full of information, and the details that matter
(price, rooms, address) are not easy to pull out. Most of this project is
about solving that second problem and measuring how well it is solved.

## My role and what I learned

I started with a regex parser. After a while, each new rule fixed some posts
and broke others, so I decided to stop tuning it and try a language model
instead, keeping the regex as a baseline. Rather than just trusting the model,
I labeled 100 posts by hand and measured both approaches on them (see the
table above).

I designed the pipeline and made the decisions above, ran it on real data for
9 weeks, and used an AI coding assistant to help write the code. The main
thing I learned is how to build a complete data pipeline end to end, from
collection to storage in a cloud database to analysis and serving.

## More

Full documentation (tables, all views, every command, the Telegram bot,
scheduling): [`docs/DETAILS.md`](docs/DETAILS.md).

*Automated collection is restricted by Facebook's and Yad2's terms of service.
This project is for learning and personal research, keeps runs small, and
phone numbers in the test set are masked.*
