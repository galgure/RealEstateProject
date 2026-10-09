# Real Estate Data from Facebook Groups

A Python project that collects apartment-for-rent posts from Facebook groups
(written in Hebrew) and turns them into clean, structured data.

Many posts are free text, and many put all the details inside a photo or a
designed flyer. This project handles both: it reads text with regular
expressions and reads images with OCR (Tesseract, Hebrew + English).

## What stage 1 (cleaning) produces

From a post like:

> להשכרה בתל אביב! דירת 3 חדרים ברחוב דיזנגוף 120, 70 מ״ר, קומה 3 עם מעלית. מחיר: 7,800 ש״ח. כניסה ב-1.11. ללא תיווך. לפרטים: 054-1234567

it produces:

| price | rooms | size_sqm | floor | city | street | phone | entry_date | broker | features |
|---|---|---|---|---|---|---|---|---|---|
| 7800 | 3.0 | 70 | 3 | תל אביב | דיזנגוף 120 | 054-1234567 | 1/11 | False | elevator |

It also drops posts that aren't listings, such as people looking for an
apartment or selling furniture.

## Project structure

| File | What it does |
|---|---|
| `main.py` | Runs the pipeline: load posts, clean them, save CSV and JSON to `output/` |
| `facebook_data.py` | Scrapes a Facebook group with Selenium (you log in manually) |
| `data_cleaner.py` | Stage 1: turns posts (text + images) into apartment records |
| `apartment_parser.py` | Extracts each field (price, rooms, floor...) from Hebrew text |
| `image_reader.py` | OCR for images, with a fix for numbers Hebrew OCR gets wrong |
| `sample_data/` | Sample posts and flyer images to run without Facebook |
| `tests/` | Pytest tests for the parser and the cleaning stage |

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# OCR engine with Hebrew (Mac)
brew install tesseract tesseract-lang
```

## Run

```bash
python main.py                      # clean the sample posts
python main.py --group <group-url>  # scrape a Facebook group, then clean
pytest                              # run the tests
```

## Roadmap

1. Clean posts into raw apartment data (text and images) ✅
2. Collect posts and images directly from a group link
3. Add Yad2 listings
4. Store in a cloud database and analyze prices by city and neighborhood

Note: automated scraping of Facebook is restricted by Facebook's terms of
service, so this project uses sample data for development.
