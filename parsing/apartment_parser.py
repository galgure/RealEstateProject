"""
Extract structured apartment details from the free text of a rental post.

Facebook rental posts in Israel are written in Hebrew, with no fixed format.
This module uses regular expressions to pull out the fields we care about
(price, rooms, size, floor, location, phone, entry date and features) and
returns them as an `Apartment` object.

The same parser works for post text and for text read from an image with OCR,
since both end up as plain Hebrew text.
"""

import re
from dataclasses import dataclass, field, asdict
from pathlib import Path

# Reasonable monthly rent range in Israel, used to tell a price from other numbers.
MIN_RENT = 1000
MAX_RENT = 30000

KNOWN_CITIES = [
    "תל אביב", "ירושלים", "חיפה", "באר שבע", "רמת גן", "גבעתיים", "חולון",
    "בת ים", "ראשון לציון", "פתח תקווה", "פתח תקוה", "הרצליה", "רעננה",
    "כפר סבא", "נתניה", "רחובות", "אשדוד", "אשקלון", "בני ברק", "הוד השרון",
    "רמת השרון", "מודיעין", "נס ציונה", "יפו", "קרית אונו", "אור יהודה",
]

# Hebrew number words that commonly appear in posts ("שלושה חדרים", "קומה שנייה").
ROOM_WORDS = {
    "חדר אחד": 1, "חדר וחצי": 1.5, "שני חדרים": 2, "שלושה חדרים": 3,
    "ארבעה חדרים": 4, "חמישה חדרים": 5, "שישה חדרים": 6,
}
FLOOR_WORDS = {
    "קרקע": 0, "ראשונה": 1, "שנייה": 2, "שניה": 2, "שלישית": 3, "רביעית": 4,
    "חמישית": 5, "שישית": 6, "שביעית": 7, "שמינית": 8, "תשיעית": 9, "עשירית": 10,
}

# Feature name -> words that mean the apartment has it.
FEATURE_KEYWORDS = {
    "parking": ["חניה", "חנייה", "חניית"],
    "balcony": ["מרפסת"],
    "safe_room": ['ממ"ד', "ממד"],
    "elevator": ["מעלית"],
    "furnished": ["מרוהטת", "מרוהט", "ריהוט מלא"],
    "air_conditioning": ["מזגן", "מזגנים", "מיזוג"],
    "pets_allowed": ["בעלי חיים", "חיות מחמד", "ידידותית לכלבים"],
}

# Posts from people *looking* for an apartment are not listings, so we drop them.
SEEKER_PATTERN = re.compile(r"(מחפש|מחפשת|מחפשים)\s+(דירה|דירת|חדר|יחידת)")


@dataclass
class Apartment:
    price: int | None = None
    rooms: float | None = None
    size_sqm: int | None = None
    floor: int | None = None
    city: str | None = None
    neighborhood: str | None = None
    street: str | None = None
    house_number: int | None = None
    phone: str | None = None
    entry_date: str | None = None
    broker: bool | None = None
    features: list[str] = field(default_factory=list)
    listing_type: str = "apartment"  # "apartment", "room" (in a shared flat) or "sublet"
    source: str = "text"  # "text", "image" or "text+image"
    parser: str = "regex"  # what made this record: "regex", "ai" or "yad2" (Yad2's own fields)

    def to_dict(self):
        data = asdict(self)
        data["features"] = ", ".join(self.features)
        return data

    def has_core_details(self):
        """A post is useful only if we found at least a price or a room count."""
        return self.price is not None or self.rooms is not None


def normalize_text(text):
    """Unify Hebrew punctuation and whitespace so the patterns stay simple."""
    text = text.replace("\u05f4", '"').replace("\u05f3", "'")  # ״ ׳ -> " '
    text = text.replace("“", '"').replace("”", '"')
    text = re.sub(r"[\u200e\u200f\u202a-\u202e]", "", text)  # invisible direction marks
    return re.sub(r"[ \t]+", " ", text)


def _to_number(number_text):
    return float(number_text.replace(",", ""))


# "3000 לשותף" is the price per roommate, not the rent of the apartment.
PER_PERSON = re.compile(r'\s*(?:₪|ש"ח|שח|שקל(?:ים)?|ש\'ח)?\s*(?:ל|פר |לכל )(?:שותף|שותפה|אחד|אחת|אדם|נפש|חדר|דייר)')


def extract_price(text):
    # 1. A number after a "price" word, or next to a currency sign, is the most reliable.
    #    The "price" word comes first: "מחיר: 6000" beats an earlier "3000 שקל לשותף".
    currency = r'(?:₪|ש"ח|שח|שקל(?:ים)?|ש\'ח)'
    price_words = r"(?:מחיר|שכר דירה|שכ\"ד|שכירות|להשכרה ב)"
    patterns = [
        rf"{price_words}\s*:?\s*(\d{{1,2}}[,.]?\d{{3}})",
        rf"(\d{{1,2}}[,.]?\d{{3}})\s*{currency}",
        rf"{currency}\s*(\d{{1,2}}[,.]?\d{{3}})",
    ]
    for pattern in patterns:
        for match in re.finditer(pattern, text):
            if PER_PERSON.match(text, match.end(1)):
                continue
            value = int(_to_number(match.group(1).replace(".", "")))
            if MIN_RENT <= value <= MAX_RENT:
                return value

    # 2. Fall back to any standalone 4-5 digit number in the rent range,
    #    skipping numbers that are part of a phone number or a size.
    for match in re.finditer(r"(?<![\d-])(\d{1,2},?\d{3})(?![\d-])", text):
        following = text[match.end():match.end() + 6]
        if re.match(r'\s*(מ"ר|מטר|מ\'|מר)', following) or PER_PERSON.match(text, match.end()):
            continue
        value = int(_to_number(match.group(1)))
        if MIN_RENT <= value <= MAX_RENT:
            return value
    return None


MAX_ROOMS = 12


def extract_rooms(text):
    # The number must stand alone on the same line: "2,400\nחדר שני" is a price, not 400 rooms.
    for match in re.finditer(r"(?<![\d,.:])(\d{1,2}(?:\.5)?)[ \t]*(?:חדרים|חדר|חד'|חד\b)", text):
        rooms = float(match.group(1))
        if 1 <= rooms <= MAX_ROOMS:  # "עד 20 חדר" is a time ("until 20:00"), not 20 rooms
            return rooms
    # Room counts in words ("שני חדרים"): take the one that comes first in the post.
    in_words = [(text.find(words), value) for words, value in ROOM_WORDS.items() if words in text]
    if in_words:
        return min(in_words)[1]
    if re.search(r"דירת\s+חדר\b|סטודיו|יחידת דיור", text):
        return 1.0
    return None


# A size right after one of these words belongs to that part, not the whole apartment
# ("מרפסת 12 מ"ר" is the balcony).
PART_OF_APARTMENT = re.compile(r"(?:מרפסת|מרפסות|מחסן|גינה|חצר|גג|מרתף|מטבח|סלון)[^\d\n]{0,15}$")
# "50 מטר מהים" is a distance, not a size.
DISTANCE_AFTER = re.compile(r"\s*מ(?:ה|ן\s)")


def extract_size(text):
    for match in re.finditer(r'(?<!\d)(\d{2,3})\s*(?:מ"ר|מטר|מ\'ר|מר\b|sqm|m2)', text):
        if PART_OF_APARTMENT.search(text[max(0, match.start() - 25):match.start()]):
            continue
        if DISTANCE_AFTER.match(text, match.end()):
            continue
        return int(match.group(1))
    return None


def extract_floor(text):
    # Same line only: in "בכול קומה\n67 מ"ר" the 67 is the size on the next line.
    match = re.search(r"קומה[ \t]*:?[ \t]*(-?\d{1,2})(?!\d)(?![ \t]*(?:מ\"ר|מטר))", text)
    if match:
        return int(match.group(1))
    match = re.search(r"קומ(?:ה|ת)\s+(" + "|".join(FLOOR_WORDS) + r")", text)
    if match:
        return FLOOR_WORDS[match.group(1)]
    return None


def extract_phone(text):
    match = re.search(r"(?:\+972[\s-]?|0)(5\d)[\s-]?(\d{3})[\s-]?(\d{4})\b", text)
    if not match:
        return None
    return "0{}-{}{}".format(*match.groups())


# Short forms people use in posts, e.g. ת"א for Tel Aviv.
CITY_ABBREVIATIONS = {
    'ת"א': "תל אביב", 'ר"ג': "רמת גן", 'ב"ש': "באר שבע", 'פ"ת': "פתח תקווה",
    'ראשל"צ': "ראשון לציון", "פתח תקוה": "פתח תקווה", "תל-אביב": "תל אביב",
    "יפו": "תל אביב",  # Jaffa is part of the city of Tel Aviv-Yafo
}


def extract_city(text):
    for city in KNOWN_CITIES:
        for match in re.finditer(re.escape(city), text):
            # "שדרות ירושלים" or "רחוב חיפה" is a street named after a city, not the city.
            if re.search(r"(?:שדרות|שד'|רחוב|רח'|דרך)\s*$", text[max(0, match.start() - 8):match.start()]):
                continue
            return CITY_ABBREVIATIONS.get(city, city)
    for short, city in CITY_ABBREVIATIONS.items():
        if re.search(rf"(?<![\u0590-\u05FF])[בלמ]?{re.escape(short)}(?![\u0590-\u05FF])", text):
            return city
    return None


def load_place_names(file_name):
    """Read a reference list: one place per line, spelling variants separated by "|".

    Returns (variant, name) pairs, longest variant first, so "שדרות רוטשילד"
    is tried before "רוטשילד".
    """
    pairs = []
    path = REFERENCE_DIR / file_name
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        variants = [variant.strip() for variant in line.split("|")]
        pairs.extend((variant, variants[0]) for variant in variants)
    return sorted(pairs, key=lambda pair: len(pair[0]), reverse=True)


REFERENCE_DIR = Path(__file__).resolve().parent / "reference_data"
TEL_AVIV_STREETS = load_place_names("tel_aviv_streets.txt")
TEL_AVIV_NEIGHBORHOODS = load_place_names("tel_aviv_neighborhoods.txt")

# Words that come right after "רחוב" but aren't a street name ("ברחוב שקט" = on a quiet street).
NOT_A_STREET = {"שקט", "שקטה", "ראשי", "צדדי", "מבוקש", "המבוקש", "פסטורלי", "ירוק", "יפה", "הכי"}
# Words that tend to get caught after a place name.
STOP_WORDS = {
    "דירה", "דירת", "להשכרה", "קומה", "בקומה", "ליד", "קרוב", "עם", "מתפנה", "בעיר", "ב", "בין",
    "המבוקש", "המחיר", "השקט", "שקט", "הראשי", "פינת", "מול", "מרחק",
}


def find_known_places(text, places):
    """Every known place mentioned in the text, as (position, name, house number or None).

    A place may have a one-letter prefix (בדיזנגוף, לרוטשילד) and must stand
    as its own word, so "הרצליה" doesn't count as "הרצל". Names right after "פארק" or
    "שכונת" are a park or a neighborhood, not the street.
    """
    found = []
    taken = set()  # character positions already used by a longer name
    for variant, name in places:
        pattern = rf"(?<![\u0590-\u05FF])(?<!פארק )(?<!שכונת )[בלומ]?{re.escape(variant)}(?![\u0590-\u05FF])(?:\s+(\d{{1,3}})(?!\d)(?!\s*(?:חד|מ\"ר|מטר|קומ)))?"
        for match in re.finditer(pattern, text):
            if any(position in taken for position in range(match.start(), match.end())):
                continue
            taken.update(range(match.start(), match.end()))
            found.append((match.start(), name, match.group(1)))
    return sorted(found)


# Words that mean the next place is nearby, not where the apartment is
# ("מטר משדרות ירושלים", "ליד רחוב יחזקאל", "דקות מהים").
NEARBY = re.compile(r"(?:מטר|דקות|דקה|ליד|קרוב|סמוך|מול|פינת|בין|מרחק)[^.,\n]{0,15}$")


def is_nearby_mention(text, position):
    return bool(NEARBY.search(text[max(0, position - 25):position]))


def extract_neighborhood(text):
    known = find_known_places(text, TEL_AVIV_NEIGHBORHOODS)
    if known:
        return known[0][1]
    match = re.search(r"(?:בשכונת|שכונת|שכונה)\s+([\u0590-\u05FF\"']+(?:[ \t][\u0590-\u05FF\"']+)?)", text)
    return _strip_trailing_words(match.group(1)) if match else None


def extract_street(text):
    """Find the apartment's street and house number, as (street, number).

    1. A known Tel Aviv street with a house number ("דיזנגוף 120").
    2. Otherwise the first known street mentioned. Posts usually name the
       apartment's street first and nearby streets after it
       ("דיזנגוף ליד רחוב יחזקאל").
    3. Otherwise whatever follows the word "רחוב", for streets not on the list.

    The number is None when the post doesn't give one.
    """
    # 0. An explicit address line: "כתובת: מגן אברהם 18".
    label = re.search(r"(?:כתובת|כתובת הדירה)\s*:\s*([\u0590-\u05FF\"' ]+?)\s*(?:(\d{1,3})\b|(?=\s*(?:[,\n.]|$)))", text)
    if label and label.group(1).strip():
        name = label.group(1).strip()
        name = next((known for variant, known in TEL_AVIV_STREETS if variant == name), name)
        return name, int(label.group(2)) if label.group(2) else None

    known = [place for place in find_known_places(text, TEL_AVIV_STREETS) if not is_nearby_mention(text, place[0])]
    with_number = [place for place in known if place[2]]
    if with_number:
        _, name, number = with_number[0]
        return name, int(number)
    if known:
        return known[0][1], None

    match = re.search(r"(?:ברחוב|ברח'|רחוב|רח')\s+([\u0590-\u05FF\"']+)(?:[ \t]([\u0590-\u05FF\"']+))?(?:[ \t]+(\d{1,3}))?", text)
    if not match or match.group(1) in NOT_A_STREET or match.group(1) in STOP_WORDS:
        return None, None
    street = match.group(1)
    second = match.group(2)
    # Keep a second word only if it looks like part of the name ("בר כוכבא", "הנרייטה סולד"),
    # not a stop word or a prefixed word like "בבניין" / "בתל" / "ומבוקש".
    if second and second not in STOP_WORDS and not (second[0] in "בול" and len(second) > 2):
        street = f"{street} {second}"
        number = match.group(3)
    else:
        number = match.group(3) if not second else None
    return street, int(number) if number else None


def _strip_trailing_words(name):
    """Drop common words that tend to get caught after a place name."""
    words = [w for w in name.split() if w not in STOP_WORDS]
    return " ".join(words) or None


def extract_entry_date(text):
    if re.search(r"כניסה\s+(?:מיידית|מידית|מיד)", text):
        return "immediate"
    match = re.search(r"כניסה\s*(?:ב-?|מ-?|:)?\s*(\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?)", text)
    return match.group(1).replace(".", "/") if match else None


def extract_broker(text):
    if re.search(r"(?:ללא|בלי|לא)\s+(?:דמי\s+)?תיווך", text):
        return False
    if "תיווך" in text or "מתווך" in text:
        return True
    # Agencies often sign with their company name instead of the word "תיווך".
    if re.search(r'נדל"ן|נדלן|שיווק נכסים|סוכנות|בבלעדיות|בלעדיות|רימקס|RE/?MAX|אנגלו סכסון', text, re.IGNORECASE):
        return True
    return None


def extract_features(text):
    found = []
    for feature, keywords in FEATURE_KEYWORDS.items():
        for keyword in keywords:
            # "ללא חניה" / "בלי מעלית" means the apartment does NOT have it.
            if re.search(rf"(?<!ללא )(?<!בלי )(?<!אין ){re.escape(keyword)}", text):
                found.append(feature)
                break
    return found


# A room in a shared flat, or a short sublet, has a much lower price than a whole
# apartment with the same number of rooms, so the statistics keep them apart.
SUBLET_PATTERN = re.compile(r"סאבלט|סבלט|sublet", re.IGNORECASE)
ROOM_PATTERN = re.compile(
    r"מחפש(?:ת|ים|ות)? שותפ"         # "מחפשת שותפה"
    r"|דירת שותפים"
    r"|מתפנ(?:ה|ים) (?:\S+ )?חדר"     # "מתפנה חדר", "מתפנים שני חדרים"
    r"|חדר(?:ים)? בדירת(?! גן)"        # "חדר בדירת 4 חדרים", but not a garden flat ("דירת גן")
    r"|roommate", re.IGNORECASE)


def extract_listing_type(text):
    if SUBLET_PATTERN.search(text):
        return "sublet"
    if ROOM_PATTERN.search(text):
        return "room"
    return "apartment"


def is_seeker_post(text):
    return bool(SEEKER_PATTERN.search(normalize_text(text)))


def parse_apartment(text, source="text"):
    """Turn the text of one post into an Apartment."""
    text = normalize_text(text)
    neighborhood = extract_neighborhood(text)
    street, house_number = extract_street(text)
    city = extract_city(text)
    if city is None and neighborhood in {name for _, name in TEL_AVIV_NEIGHBORHOODS}:
        city = "תל אביב"  # a Tel Aviv neighborhood like "הצפון הישן" tells us the city
    return Apartment(
        price=extract_price(text),
        rooms=extract_rooms(text),
        size_sqm=extract_size(text),
        floor=extract_floor(text),
        city=city,
        neighborhood=neighborhood,
        street=street,
        house_number=house_number,
        phone=extract_phone(text),
        entry_date=extract_entry_date(text),
        broker=extract_broker(text),
        features=extract_features(text),
        listing_type=extract_listing_type(text),
        source=source,
    )
