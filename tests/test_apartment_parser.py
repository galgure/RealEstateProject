import pytest

from parsing.apartment_parser import is_seeker_post, parse_apartment


def test_full_text_post():
    apartment = parse_apartment(
        "להשכרה בתל אביב! דירת 3 חדרים ברחוב דיזנגוף 120, 70 מ״ר, קומה 3 עם מעלית. "
        "מחיר: 7,800 ש״ח. כניסה ב-1.11. ללא תיווך. מרפסת. לפרטים: 054-1234567"
    )
    assert apartment.price == 7800
    assert apartment.rooms == 3
    assert apartment.size_sqm == 70
    assert apartment.floor == 3
    assert apartment.city == "תל אביב"
    assert apartment.street == "דיזנגוף"
    assert apartment.house_number == 120
    assert apartment.phone == "054-1234567"
    assert apartment.entry_date == "1/11"
    assert apartment.broker is False
    assert set(apartment.features) == {"elevator", "balcony"}


def test_price_without_comma_or_currency_sign():
    assert parse_apartment("2 חדרים, 5200 לחודש").price == 5200


def test_price_is_not_confused_with_size_or_phone():
    apartment = parse_apartment("דירה 1200 מטר, 052-1234567")
    assert apartment.price is None  # 1200 is followed by "מטר", so it's a size
    assert apartment.size_sqm is None  # but 4 digits is not a realistic apartment size
    assert apartment.phone == "052-1234567"


def test_room_count_in_words_and_half_rooms():
    assert parse_apartment("שלושה חדרים בגבעתיים").rooms == 3
    assert parse_apartment("4.5 חד' משופצת").rooms == 4.5


def test_floor_in_words():
    assert parse_apartment("קומה שנייה").floor == 2
    assert parse_apartment("קומת קרקע עם גינה").floor == 0


def test_phone_formats():
    assert parse_apartment("050 987 6543").phone == "050-9876543"
    assert parse_apartment("+972-52-111-2222").phone == "052-1112222"
    assert parse_apartment("0521112222").phone == "052-1112222"


def test_negated_features_are_not_counted():
    apartment = parse_apartment("בלי מעלית, ללא חניה, יש מרפסת")
    assert apartment.features == ["balcony"]


def test_neighborhood_and_immediate_entry():
    apartment = parse_apartment("בשכונת פלורנטין, כניסה מיידית")
    assert apartment.neighborhood == "פלורנטין"
    assert apartment.entry_date == "immediate"


def test_seeker_posts_are_detected():
    assert is_seeker_post("מחפשת דירת 2 חדרים בגבעתיים")
    assert not is_seeker_post("דירת 2 חדרים להשכרה בגבעתיים")


def test_city_abbreviations():
    assert parse_apartment('דירה להשכרה בבסר שרונה ת"א').city == "תל אביב"
    assert parse_apartment('2 חדרים בת"א').city == "תל אביב"  # with the "ב" (in) prefix
    assert parse_apartment('2 חדרים, ר"ג').city == "רמת גן"


# Real post from a Tel Aviv group (phone number changed).
OLD_NORTH_POST = """להשכרה ! בצפון הישן 🌻
3 חדרים
דיזנגוף ליד רחוב יחזקאל בין ירמיהו לנורדאו.
מרחק הליכה של חמש דקות מחוף מציצים ופארק הירקון
דירה מקסימה ומרווחת🌺
קומה 3 ללא מעלית
2 שירותים !
8,500₪
תיווך 🙂
לפרטים וסיור חייגו 050-0000000"""


def test_street_named_first_wins_over_nearby_streets():
    apartment = parse_apartment(OLD_NORTH_POST)
    assert apartment.street == "דיזנגוף"
    assert apartment.neighborhood == "הצפון הישן"
    assert apartment.city == "תל אביב"  # inferred from the neighborhood
    assert apartment.price == 8500
    assert apartment.floor == 3


@pytest.mark.parametrize("text, street, number", [
    ("דירה ברחוב שקט ומבוקש, 2 חדרים", None, None),
    ("דירת 2 חדרים ברחוב ליסין המבוקש", "ליסין", None),
    ("ברחוב רוטשילד המחיר 9000", "רוטשילד", None),
    ("דירה בפלורנטין בבניין לשימור", "פלורנטין", None),
    ("ברחוב איתיאל בתל אביב", "איתיאל", None),
    ("להשכרה בגורדון 12, קומה 2", "גורדון", 12),
    ("בשדרות רוטשילד, 3 חדרים", "רוטשילד", None),
    ("ברחוב בר כוכבא 3 חדרים", "בר כוכבא", None),
    ("דירה בהרצליה פיתוח", None, None),
    ("ברחוב הגפן 5, חולון", "הגפן", 5),
])
def test_street_extraction(text, street, number):
    apartment = parse_apartment(text)
    assert (apartment.street, apartment.house_number) == (street, number)


JAFFA_SHARED_POST = """להשכרה ברחוב מגן אברהם !!
דירת 3 חדרים ענקיתתת עם חדרים גדולים ותקרות גבוהות כמו של פעם
הדירה בקומה 1 עם שני כיווני אוויר, מטבח מופרד מהסלון, מרפסת סגורה, חיפויי עץ על הקירות
הדירה מושלמת לשותפים : לכל אחד חדר ענקי, סלון מרווח מושלם לאירוח ומרפסת כיפית
מיקום מעולה בצפון יפו: על ניסן נתיב, מטר מתחנת הרכבת הקלה ושדרות ירושלים, מטר מחוף הים, שוק הפשפשים וכל מה שכיף בעיר הזאת
רק 3000 שקל לשותף! מחיר מצחיק
כתובת: מגן אברהם 18
מחיר: 6000 ש"ח
גודל: 100 מטר בנוי + 7 מרפסת סגורה
חניה: מלא מתחת לבניין
קומה: 1
כניסה: מיידית
לקביעת פגישה בדירה דברו איתי
054-0000000 ישראל ישראלי
"הבניין" חברה לשיווק נדל"ן"""


def test_shared_flat_with_address_label_and_agency():
    apartment = parse_apartment(JAFFA_SHARED_POST)
    assert apartment.price == 6000  # not the 3000 per roommate
    assert apartment.rooms == 3
    assert apartment.floor == 1
    assert apartment.size_sqm == 100
    assert apartment.city == "תל אביב"  # Jaffa, and "שדרות ירושלים" is a street, not Jerusalem
    assert apartment.neighborhood == "צפון יפו"
    assert (apartment.street, apartment.house_number) == ("מגן אברהם", 18)
    assert apartment.broker is True  # a real-estate agency, even without the word "תיווך"


def test_price_per_roommate_is_skipped():
    assert parse_apartment("דירת 3 חדרים, 2500 ש\"ח לשותף, סה\"כ 7500 לחודש").price == 7500


def test_jerusalem_boulevard_is_not_the_city():
    assert parse_apartment("דירה ליד שדרות ירושלים ביפו").city == "תל אביב"


def test_balcony_size_is_not_the_apartment_size():
    # From real posts the quality report flagged as "12 sqm, 3 rooms".
    assert parse_apartment('דירת 3 חדרים, מרפסת 12 מ"ר, סה"כ 80 מ"ר').size_sqm == 80
    assert parse_apartment('4 חד 100 מ"ר + מרפסת 18 מ"ר').size_sqm == 100
    assert parse_apartment('2 חדרים עם מרפסת שמש 15 מ"ר').size_sqm is None


def test_distance_is_not_the_apartment_size():
    assert parse_apartment('3 חדרים 70 מ"ר, 50 מטר מהים').size_sqm == 70
    assert parse_apartment("2 חדרים, 200 מטר מהפארק").size_sqm is None


# Real posts the quality report flagged (phone numbers removed).

def test_price_on_the_line_before_is_not_a_room_count():
    text = ("מתפנים שני חדרים בדירת שלושה שותפים ברחוב החלוצים\n"
            "חדר אחד גדול מאוד ומרווח שפונה לרחוב החלוצים עם מרפסת משותפת 2,400\n"
            "חדר שני קטן קצת יותר קטן אבל עדיין מרווח ונעים, עורפי ושקט יותר ב2,150 !")
    assert parse_apartment(text).rooms == 2  # "שני חדרים", not 400


def test_time_is_not_a_room_count():
    text = "מראה ראשון ושני מ 18:00 עד 20  חדר עם מקלחת ושירותים פרטיים במרכז דיזנגוף!"
    assert parse_apartment(text).rooms is None


def test_size_on_the_next_line_is_not_the_floor():
    text = 'דירת 3 חדרים\nקומה שלישית\n2 מעליות\n2 ממ"ק בכול קומה\n67 מ"ר +12 מ"ר מרפסת\nמחיר 11000 ש"ח'
    apartment = parse_apartment(text)
    assert apartment.floor == 3
    assert apartment.size_sqm == 67
    assert apartment.price == 11000


def test_street_name_stops_at_the_end_of_the_line():
    assert parse_apartment("דירה ברחוב החלוצים\nחדר אחד גדול").street == "החלוצים"


def test_listing_type():
    assert parse_apartment("סאבלט בחדר מרווח עם מרפסת גדולה בתל אביב").listing_type == "sublet"
    assert parse_apartment("מתפנים שני חדרים בדירת שלושה שותפים").listing_type == "room"
    assert parse_apartment("מחפשת שותפה לא מעשנת, 3,675 ₪").listing_type == "room"
    assert parse_apartment("דירת 3 חדרים, מתאימה גם לשותפים, 7,000 ש\"ח").listing_type == "apartment"
    assert parse_apartment("4 חדרים בדירת גן עם חצר").listing_type == "apartment"
