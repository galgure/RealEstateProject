import re


def clean_apartments_data(raw_text):
    print("מתחיל בניקוי וסידור הנתונים...")

    # מפרקים את הטקסט הארוך חזרה לרשימה של מודעות בודדות
    posts = raw_text.split("--- מודעה הבאה ---")

    clean_apartments = []

    for post in posts:
        # מדלגים על פוסטים ריקים או קצרים מדי
        if len(post.strip()) < 10:
            continue

        # שימוש ב-Regex כדי למצוא את כל המספרים בפוסט (כולל כאלו עם פסיק כמו 4,500)
        numbers_found = re.findall(r'[\d,]+', post)

        price = None
        for num_str in numbers_found:

            # מנקים את הפסיק (אם יש) והופכים ממחרוזת למספר שלם
            clean_str = num_str.replace(',', '')
            if clean_str.isdigit():
                num = int(clean_str)

            # מסננים: האם זה נראה כמו שכר דירה הגיוני בתל אביב?
            if 1500 <= num <= 20000:
                price = num
                break  # מצאנו מחיר, אפשר לעצור את החיפוש בפוסט הזה

        # מכניסים לרשימה *רק* מודעות שהצלחנו לחלץ מהן מחיר
        if price is not None:
            apartment_data = {
                "price": price,
                "text_snippet": post.strip()[:100] + "..."  # שומרים הצצה קטנה לטקסט לבקרה
            }
            clean_apartments.append(apartment_data)

    print(f"סוננו ונוקו {len(clean_apartments)} דירות רלוונטיות.")
    return clean_apartments