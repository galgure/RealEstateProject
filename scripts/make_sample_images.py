"""
Create the sample flyer images in sample_data/images/.

These stand in for posts where the landlord uploaded a picture with the
details instead of typing them. Needs Pillow with RTL text support (libraqm).
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONT_PATH = "/usr/share/fonts/truetype/freefont/FreeSans.ttf"  # any font with Hebrew letters
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "sample_data" / "images"

FLYERS = {
    "flyer_ramat_gan.png": [
        "דירה להשכרה ברמת גן",
        "3.5 חדרים, 85 מ\"ר",
        "קומה 4 עם מעלית",
        "מחיר: 6,200 ש\"ח",
        "חניה ומרפסת שמש",
        "כניסה ב-1/12",
        "לפרטים: 052-7654321",
    ],
    "flyer_haifa.png": [
        "להשכרה בחיפה",
        "בשכונת כרמליה",
        "4 חדרים, 100 מ\"ר",
        "קומה 2, ממ\"ד",
        "4,300 ש\"ח לחודש",
        "טלפון 054-1112233",
    ],
}


def make_flyer(lines, path):
    font = ImageFont.truetype(FONT_PATH, 44)
    image = Image.new("RGB", (900, 120 + 80 * len(lines)), "white")
    draw = ImageDraw.Draw(image)
    for row, line in enumerate(lines):
        draw.text((850, 60 + row * 80), line, font=font, fill="black", anchor="ra", direction="rtl")
    image.save(path)


if __name__ == "__main__":
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, lines in FLYERS.items():
        make_flyer(lines, OUTPUT_DIR / name)
        print(f"Created {OUTPUT_DIR / name}")
