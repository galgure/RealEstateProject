from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from webdriver_manager.chrome import ChromeDriverManager
from bs4 import BeautifulSoup
import time


def scrape_facebook_group(group_url):
    print("פותח דפדפן...")
    # הגדרת סלניום - פתיחת כרום
    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service)

    # ניווט לקבוצה
    driver.get(group_url)

    # פייסבוק דורש זמן טעינה וגלילה
    input("אנא התחברי לפייסבוק בדפדפן שנפתח. בסיום, חזרי לכאן (ל-PyCharm) ולחצי Enter כדי להמשיך בשאיבה...")

    # גלילה פשוטה למטה כדי לטעון עוד פוסטים
    driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
    time.sleep(5)  # המתנה לטעינת הפוסטים החדשים

    print("מחפש ולוחץ על כפתורי 'עוד' כדי לפתוח מודעות מלאות...")

    # חיפוש כל האלמנטים שמכילים את המילה 'עוד' (או See more באנגלית)
    more_buttons =  more_buttons = driver.find_elements("xpath", "//div[@role='button' and contains(., 'עוד')]")
    for btn in more_buttons:
        try:
            # לחיצה על הכפתור בעזרת JavaScript כדי למנוע חסימות
            driver.execute_script("arguments[0].click();", btn)
            time.sleep(0.5)  # המתנה קטנה בין לחיצה ללחיצה
        except:
            pass  # אם הכפתור לא לחיץ, פשוט תמשיך הלאה

    # לקיחת קוד ה-HTML השלם אחרי הגלילה
    html_content = driver.page_source
    driver.quit()  # סגירת הדפדפן

    # העברת המידע ל-BeautifulSoup לניתוח
    print("מנתח את הנתונים...")
    soup = BeautifulSoup(html_content, 'html.parser')

    # מוצא את כל האלמנטים שמכילים את התווית הספציפית של פוסטים
    posts = soup.find_all('div', class_='xdj266r x14z9mp xat24cr x1lziwak x1vvkbs x126k92a')

    # עובר פוסט-פוסט ומוציא ממנו את הטקסט הנקי
    clean_texts = ""
    for post in posts:
        clean_texts += post.get_text(separator=' ', strip=True) + "\n\n--- מודעה הבאה ---\n\n"

    return clean_texts


# הפעלת הפונקציה על קבוצת דירות לדוגמה (ניתן להחליף לינק)
if __name__ == "__main__":
    url = "https://www.facebook.com/groups/107026602654941"  # קבוצה ציבורית לדוגמה
    result = scrape_facebook_group(url)
    print("--- תוצאות הסריקה ---")
    print(result[:1000])  # מדפיס את 1000 התווים הראשונים