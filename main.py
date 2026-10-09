# כאן אנחנו מייבאים את הפונקציות שיצרנו בקבצים האחרים
from facebook_data import scrape_facebook_group
from data_cleaner import clean_apartments_data


# from scraper_yad2 import scrape_yad2  <-- נוסיף בהמשך
# from data_cleaner import clean_data   <-- נוסיף בשבוע 2

def main():
    print("--- מתחיל תהליך איסוף נתוני נדלן ---")

    # שלב 1: איסוף נתונים מפייסבוק
    fb_url = "https://www.facebook.com/groups/333022240594651/"
    fb_raw_data = scrape_facebook_group(fb_url)
    print(f"נאסף טקסט מפייסבוק באורך {len(fb_raw_data)} תווים.")
    print(fb_raw_data)

    clean_data = clean_apartments_data(fb_raw_data)
    print("\n--- הנתונים הנקיים ---")
    for apt in clean_data:
        print(apt)


    # שלב 2: איסוף נתונים מיד2 (מוסתר כרגע עד שנפתח אותו)
    # yad2_raw_data = scrape_yad2("beer_sheva")

    # שלב 3: איחוד וניקוי (מוסתר כרגע)
    # all_data = fb_raw_data + yad2_raw_data
    # clean_apartments = clean_data(all_data)

    # שלב 4: שמירה למסד הנתונים בענן (מוסתר כרגע)
    # save_to_db(clean_apartments)

    print("--- התהליך הסתיים בהצלחה! ---")


# פקודה שמוודאת שהסקריפט רץ רק אם הפעלנו אותו ישירות
if __name__ == "__main__":
    main()