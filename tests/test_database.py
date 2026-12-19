import os

import pytest

from db import database
from parsing.data_cleaner import clean_apartments_data


def database_urls():
    urls = ["sqlite"]
    # GitHub Actions also runs these tests against a real PostgreSQL database, like Neon.
    if os.environ.get("TEST_DATABASE_URL"):
        urls.append(os.environ["TEST_DATABASE_URL"])
    return urls


@pytest.fixture(params=database_urls())
def engine(request, tmp_path):
    if request.param == "sqlite":
        url = f"sqlite:///{tmp_path / 'test.db'}"
    else:
        url = database.database_url_from(request.param)
    engine = database.connect(url)
    yield engine
    database.drop_views(engine)
    database.metadata.drop_all(engine)
    engine.dispose()


POSTS = [
    {"id": "1", "text": "דירת 3 חדרים בתל אביב, 7,800 ש\"ח", "images": []},
    {"id": "2", "text": "מחפשת דירה בגבעתיים", "images": []},
]


def test_only_new_posts_are_returned(engine):
    assert [post["id"] for post in database.save_raw_posts(engine, POSTS)] == ["1", "2"]

    again = POSTS + [{"id": "3", "text": "2 חדרים 5000 ש\"ח", "images": ["https://example.com/a.jpg"]}]
    assert [post["id"] for post in database.save_raw_posts(engine, again)] == ["3"]
    assert database.count_rows(engine)["raw_posts"] == 3


def test_same_post_twice_in_one_scrape_is_saved_once(engine):
    new = database.save_raw_posts(engine, [POSTS[0], POSTS[0]])
    assert len(new) == 1
    assert database.count_rows(engine)["raw_posts"] == 1


def test_raw_posts_load_back_in_scraper_shape(engine):
    post = {"id": "9", "text": "שלום", "images": ["https://example.com/a.jpg"]}
    database.save_raw_posts(engine, [post])
    # not read with OCR yet; posts without a site are from Facebook
    assert database.load_raw_posts(engine) == [{**post, "image_text": None, "site": "facebook", "data": None}]


def test_reparsed_apartment_replaces_old_record(engine):
    database.save_raw_posts(engine, POSTS)
    records = clean_apartments_data(POSTS)
    assert database.save_apartments(engine, records) == 1

    records[0]["price"] = 7000
    database.save_apartments(engine, records)
    assert database.count_rows(engine)["apartments"] == 1
    with engine.connect() as connection:
        assert connection.scalar(database.select(database.apartments.c.price)) == 7000


def test_run_is_recorded(engine):
    run_id = database.start_run(engine, "https://www.facebook.com/groups/123")
    database.finish_run(engine, run_id, posts_found=10, new_posts=4, apartments_saved=3)
    with engine.connect() as connection:
        run = connection.execute(database.select(database.scrape_runs)).mappings().one()
    assert (run["posts_found"], run["new_posts"], run["apartments_saved"]) == (10, 4, 3)
    assert run["finished_at"] is not None


def test_neon_link_uses_psycopg_driver(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:secret@ep-cool-name.eu-central-1.aws.neon.tech/neondb?sslmode=require")
    assert database.database_url().startswith("postgresql+psycopg://user:secret@ep-cool-name")


def test_no_database_url_uses_local_file(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "")
    assert database.database_url() == database.LOCAL_DATABASE


def test_new_column_is_added_to_an_older_table(engine):
    database.drop_views(engine)
    with engine.begin() as connection:
        connection.execute(database.text("ALTER TABLE apartments DROP COLUMN house_number"))
    database.add_missing_columns(engine)
    columns = {column["name"] for column in database.inspect(engine).get_columns("apartments")}
    assert "house_number" in columns


def test_failed_group_is_recorded_and_others_still_run(engine):
    from main import process
    process(engine, "https://www.facebook.com/groups/broken/", [], error="page did not load")
    process(engine, "https://www.facebook.com/groups/ok/", POSTS, caught_up=True)
    with engine.connect() as connection:
        runs = connection.execute(database.select(database.scrape_runs).order_by("run_id")).mappings().all()
    assert [(run["status"], run["error"]) for run in runs] == [("failed", "page did not load"), ("ok", None)]
    assert database.known_post_ids(engine) == {"1", "2"}
    assert runs[1]["caught_up"] is True
    assert database.visited_groups(engine) == {"https://www.facebook.com/groups/ok/"}


def test_image_text_is_read_once_and_reused(engine, monkeypatch):
    calls = []
    monkeypatch.setattr("parsing.data_cleaner.read_text_from_image",
                        lambda image: calls.append(image) or "דירת 2 חדרים, 6,000 ש\"ח")
    database.save_raw_posts(engine, [{"id": "9", "text": "", "images": ["flyer.jpg"]}])

    for _ in range(2):  # the first clean reads the image, the re-clean reuses the saved text
        posts = database.load_raw_posts(engine)
        apartments = clean_apartments_data(posts)
        database.save_image_texts(engine, posts)
        assert apartments[0]["price"] == 6000

    assert calls == ["flyer.jpg"]


def save(engine, post_id, text="", group=None, **fields):
    """Save one raw post and its apartment record."""
    database.save_raw_posts(engine, [{"id": post_id, "text": text, "images": []}], group_url=group)
    database.save_apartments(engine, [{"post_id": post_id, **fields}])


def test_same_apartment_in_two_groups_is_kept_once(engine):
    save(engine, "1", "דירה יפה בפלורנטין", group="g1", phone="054-0000001", price=6000, rooms=3)
    save(engine, "2", "דירה מהממת, פלורנטין!", group="g2", phone="054-0000001", price=6000, rooms=3)
    save(engine, "3", "דירה אחרת", phone="054-0000001", price=8000, rooms=4)  # same broker, another flat

    unique = {row["post_id"]: row for row in database.query_view(engine, "apartments_unique")}
    assert set(unique) == {"1", "3"}  # the first post of each apartment
    assert unique["1"]["times_posted"] == 2
    assert unique["3"]["times_posted"] == 1
    assert database.count_rows(engine)["apartments_unique"] == 2


def test_posts_without_phone_match_only_on_identical_text(engine):
    save(engine, "1", "3 חדרים ברוטשילד 9000", price=9000, rooms=3)
    save(engine, "2", "3 חדרים ברוטשילד 9000", price=9000, rooms=3)  # copied word for word
    save(engine, "3", "3 חדרים, רוטשילד, 9000", price=9000, rooms=3)
    save(engine, "4", "", price=5000, rooms=2)  # image-only posts never match each other
    save(engine, "5", "", price=5000, rooms=2)

    unique = {row["post_id"] for row in database.query_view(engine, "apartments_unique")}
    assert unique == {"1", "3", "4", "5"}


def test_quality_views(engine):
    save(engine, "1", "a", price=6000, rooms=3, size_sqm=70, city="תל אביב")
    save(engine, "2", "b", price=300, rooms=4, size_sqm=20)  # price is probably per night or a typo
    database.save_raw_posts(engine, [{"id": "3", "text": "מחפשת דירה", "images": []}])  # not an apartment

    issues = {(row["post_id"], row["issue"]) for row in database.query_view(engine, "quality_issues")}
    assert issues == {("2", "price out of range"), ("2", "too small for the rooms")}

    [coverage] = database.query_view(engine, "quality_field_coverage")
    assert coverage["apartments"] == 2
    assert float(coverage["price_pct"]) == 100
    assert float(coverage["city_pct"]) == 50
    assert float(coverage["phone_pct"]) == 0

    [today] = database.query_view(engine, "quality_by_day")
    assert (today["posts"], today["apartments"], float(today["price_found_pct"])) == (3, 2, 100)


def test_quality_report_prints(engine, capsys):
    import main
    save(engine, "1", "a", phone="054-0000001", price=6000, rooms=3)
    save(engine, "2", "b", phone="054-0000001", price=6000, rooms=3)
    main.print_quality_report(engine)
    assert "2 apartments, 1 unique" in capsys.readouterr().out


def test_rent_statistics(engine):
    # Three 3-room apartments: the median is the middle price, 7,000.
    save(engine, "1", "a", phone="054-0000001", price=6000, rooms=3, size_sqm=60, neighborhood="פלורנטין", city="תל אביב", broker=True)
    save(engine, "2", "b", phone="054-0000002", price=7000, rooms=3, size_sqm=70, neighborhood="פלורנטין", city="תל אביב", broker=True)
    save(engine, "3", "c", phone="054-0000003", price=20000, rooms=3, size_sqm=100, neighborhood="פלורנטין", city="תל אביב", broker=True)
    # Four 2-room apartments: the median is the average of the two middle prices, (5,000 + 6,000) / 2.
    for post_id, price in [("4", 4000), ("5", 5000), ("6", 6000), ("7", 9000)]:
        save(engine, post_id, post_id, phone=f"054-000000{post_id}", price=price, rooms=2)
    # Left out of the statistics:
    save(engine, "8", "8", phone="054-0000002", price=7000, rooms=3)  # a repost of apartment 2
    save(engine, "9", "9", phone="054-0000009", price=2500, rooms=3, listing_type="room")  # a room in a shared flat
    save(engine, "10", "10", phone="054-0000010", price=300, rooms=3)  # quality_issues flags the price

    assert {row["post_id"] for row in database.query_view(engine, "rent_base")} == {"1", "2", "3", "4", "5", "6", "7"}

    by_rooms = {float(row["rooms"]): row for row in database.query_view(engine, "rent_by_rooms")}
    assert float(by_rooms[3]["median_price"]) == 7000
    assert by_rooms[3]["listings"] == 3
    assert float(by_rooms[3]["avg_price_per_sqm"]) == 133  # (100 + 100 + 200) / 3, rounded
    assert float(by_rooms[2]["median_price"]) == 5500

    [florentin] = database.query_view(engine, "rent_by_neighborhood")
    assert (florentin["neighborhood"], florentin["listings"], float(florentin["median_price"])) == ("פלורנטין", 3, 7000)
    assert float(florentin["avg_rooms"]) == 3

    by_broker = {(float(row["rooms"]), row["broker"]): float(row["median_price"]) for row in database.query_view(engine, "rent_by_broker")}
    assert by_broker == {(3, "broker"): 7000, (2, "not said"): 5500}

    [today] = database.query_view(engine, "rent_by_day")
    assert (today["listings"], float(today["median_price"])) == (7, 6000)


def test_rent_statistics_report_prints(engine, capsys):
    import main
    for post_id, price in [("1", 5000), ("2", 6000), ("3", 7000)]:
        save(engine, post_id, post_id, phone=f"054-000000{post_id}", price=price, rooms=2, neighborhood="נווה צדק", city="תל אביב")
    main.print_rent_statistics(engine)
    output = capsys.readouterr().out
    assert "Based on 3 whole apartments" in output
    assert "6,000 ₪" in output
    assert "נווה צדק" in output


def test_same_flat_on_facebook_and_yad2_is_kept_once(engine):
    # Yad2 listings have no phone, so the street and house number match them.
    save(engine, "1", "3 חדרים בדיזנגוף 200, 7800", phone="054-0000001", price=7800, rooms=3,
         street="דיזנגוף", house_number=200)
    database.save_raw_posts(engine, [{"id": "yad2-abc", "text": "דירה להשכרה", "images": [], "site": "yad2",
                                      "data": {"token": "abc"}}], group_url="https://www.yad2.co.il/realestate/rent")
    database.save_apartments(engine, [{"post_id": "yad2-abc", "price": 7800, "rooms": 3, "street": "דיזנגוף",
                                       "house_number": 200, "source": "yad2"}])
    save(engine, "2", "4 חדרים בדיזנגוף 200", price=9500, rooms=4, street="דיזנגוף", house_number=200)  # another flat

    unique = {row["post_id"]: row for row in database.query_view(engine, "apartments_unique")}
    assert set(unique) == {"1", "2"}
    assert unique["1"]["times_posted"] == 2
    assert database.count_rows(engine)["posts_by_site"] == {"facebook": 2, "yad2": 1}
    [yad2_post] = [post for post in database.load_raw_posts(engine) if post["site"] == "yad2"]
    assert yad2_post["data"] == {"token": "abc"}


def test_delete_apartments_keeps_the_raw_post(engine):
    save(engine, "1", "חניה להשכרה", price=800, rooms=1)
    assert database.delete_apartments(engine, ["1"]) == 1
    assert database.count_rows(engine)["apartments"] == 0
    assert database.count_rows(engine)["raw_posts"] == 1


def test_read_only_connect_changes_nothing(tmp_path):
    # The dashboard opens the database read-only: no tables are created.
    url = f"sqlite:///{tmp_path / 'new.db'}"
    engine = database.connect(url, read_only=True)
    with engine.connect() as connection:
        tables = connection.exec_driver_sql("SELECT name FROM sqlite_master").fetchall()
    assert tables == []
    engine.dispose()


def test_dashboard_reads_only_summary_columns(engine):
    # The columns the dashboard loads from rent_base exist, and none of them is private.
    import sqlalchemy
    columns = ", ".join(database.DASHBOARD_BASE_COLUMNS)
    with engine.connect() as connection:
        connection.execute(sqlalchemy.text(f"SELECT {columns} FROM rent_base"))
    assert not {"phone", "text"} & set(database.DASHBOARD_BASE_COLUMNS)
