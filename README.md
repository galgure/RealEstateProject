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
| `facebook_data.py` | Collects post text and photo links from a Facebook group with Selenium |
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

To collect from a Facebook group, paste its link into `GROUP_URL` at the top
of `main.py` and run it. Chrome opens; the first time, log in to Facebook in
that window and press Enter in the terminal. The login is saved in
`.chrome_profile/` (ignored by git), so later runs skip this step.

```bash
python main.py                               # GROUP_URL empty: clean the sample posts
python main.py --group <group-url>           # scrape a group, then clean
python main.py --posts output/raw_posts.json # re-clean posts collected earlier
pytest                                       # run the tests
```

Raw posts are saved to `output/raw_posts.json`, the clean apartments to
`output/apartments.csv` and `output/apartments.json`.

## Roadmap

1. Clean posts into raw apartment data (text and images) ✅
2. Collect posts and images directly from a group link ✅
3. Add Yad2 listings
4. Store in a cloud database and analyze prices by city and neighborhood

Note: automated collection of data is restricted by Facebook's terms of
service. This project is for learning and personal research, keeps runs
small, and is developed against sample data.
