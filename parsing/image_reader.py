"""
Read Hebrew text out of post images with OCR (Tesseract).

Many landlords post a photo or a designed flyer instead of typing the details.
We run OCR on those images so the same text parser can handle them.

Tesseract must be installed on the computer, with the Hebrew language pack:
    Mac:    brew install tesseract tesseract-lang
    Ubuntu: sudo apt install tesseract-ocr tesseract-ocr-heb
"""

import re
from io import BytesIO
from pathlib import Path
from urllib.request import urlopen

import pytesseract
from PIL import Image, ImageOps

HEBREW_LETTER = re.compile(r"[\u0590-\u05FF]")
NUMBER = re.compile(r"\d[\d.,/:-]*\d|\d")


def load_image(source):
    """Open an image from a local path or an http(s) URL."""
    source = str(source)
    if source.startswith(("http://", "https://")):
        with urlopen(source, timeout=15) as response:
            return Image.open(BytesIO(response.read()))
    return Image.open(Path(source))


def prepare_for_ocr(image):
    """Grayscale, enlarge small images and boost contrast; OCR is much more accurate this way."""
    image = ImageOps.exif_transpose(image).convert("L")
    if image.width < 1000:
        scale = 1000 / image.width
        image = image.resize((int(image.width * scale), int(image.height * scale)))
    return ImageOps.autocontrast(image)


def _read_words(image, lang):
    """Run OCR and return each word with its position on the image."""
    data = pytesseract.image_to_data(image, lang=lang, output_type=pytesseract.Output.DICT)
    words = []
    for i, text in enumerate(data["text"]):
        if text.strip():
            box = (data["left"][i], data["top"][i], data["width"][i], data["height"][i])
            line = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
            words.append({"text": text, "box": box, "line": line})
    return words


def _overlap(box_a, box_b):
    """How much two word boxes overlap, from 0 (not at all) to 1 (fully)."""
    ax, ay, aw, ah = box_a
    bx, by, bw, bh = box_b
    width = min(ax + aw, bx + bw) - max(ax, bx)
    height = min(ay + ah, by + bh) - max(ay, by)
    if width <= 0 or height <= 0:
        return 0.0
    return (width * height) / min(aw * ah, bw * bh)


def _fix_numbers(hebrew_words, english_words):
    """Replace numbers in the Hebrew OCR with the English OCR's reading.

    Tesseract's Hebrew model often garbles numbers such as "4,300" (it may read
    just "0"), while the English model reads digits reliably. For every word
    that has digits and no Hebrew letters, we take the number from the English
    word found at the same spot on the image.
    """
    for word in hebrew_words:
        if not NUMBER.search(word["text"]) or HEBREW_LETTER.search(word["text"]):
            continue
        match = max(english_words, key=lambda other: _overlap(word["box"], other["box"]), default=None)
        if match is None or _overlap(word["box"], match["box"]) < 0.5:
            continue
        english_number = NUMBER.search(match["text"])
        if english_number:
            word["text"] = NUMBER.sub(english_number.group(), word["text"], count=1)
    return hebrew_words


def _join_lines(words):
    lines = {}
    for word in words:
        lines.setdefault(word["line"], []).append(word["text"])
    return "\n".join(" ".join(line_words) for line_words in lines.values())


def read_text_from_image(source):
    """Return the text found in one image, or an empty string if it can't be read."""
    try:
        image = prepare_for_ocr(load_image(source))
        hebrew_words = _read_words(image, lang="heb")
        english_words = _read_words(image, lang="eng")
        return _join_lines(_fix_numbers(hebrew_words, english_words))
    except (OSError, pytesseract.TesseractError) as error:
        print(f"Could not read image {source}: {error}")
        return ""
