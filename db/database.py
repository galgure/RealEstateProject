"""
Store posts and apartments in a database, so every run adds to the history.

Three tables:
- raw_posts:   every post exactly as it was scraped, from Facebook or Yad2 (the "raw layer").
               Keeping the raw text means a better parser can re-clean old posts
               later without scraping Facebook again.
- apartments:  the clean apartment details parsed from each post (the "clean layer").
- scrape_runs: one row per group per run: when it ran, where the posts came from,
               how many were new, and whether it failed.

- ai_extractions: every answer the AI parser got from the model, by prompt version
               and model, so nothing is paid for twice (see parsing/ai_parser.py).

And two small tables for the Telegram alerts (see bot/alerts.py):
- alert_filters: one row per Telegram chat: the search it set (max price, rooms...).
- sent_alerts:   which apartment was already sent to which chat, so nothing is sent twice.

On top of the tables, the SQL views in db/sql/views/ remove duplicate apartments
and check data quality. They are rebuilt every time the database is opened.

Where the data goes:
- If DATABASE_URL is set (in the environment or in a `.env` file), it uses that
  database, for example a free PostgreSQL database on Neon.
- Otherwise it uses a local SQLite file, output/apartments.db, so the project
  also works offline and in tests.
"""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import (
    JSON, Boolean, Column, DateTime, Float, ForeignKey, Integer, MetaData, String, Table, Text,
    bindparam, create_engine, func, inspect, select, text,
)
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

LOCAL_DATABASE = "sqlite:///output/apartments.db"
VIEWS_DIR = Path(__file__).parent / "sql" / "views"

# The public dashboard (dashboard/app.py, deployed on Streamlit Community Cloud) logs in
# to Neon as this read-only user. It may read only the summary views and two columns
# of rent_base, never the tables with phone numbers and post texts.
DASHBOARD_ROLE = "dashboard_reader"
DASHBOARD_VIEWS = ["rent_by_rooms", "rent_by_neighborhood", "rent_by_broker", "rent_by_day"]
DASHBOARD_BASE_COLUMNS = ["price", "first_posted_at"]

metadata = MetaData()

raw_posts = Table(
    "raw_posts", metadata,
    Column("post_id", String, primary_key=True),
    Column("group_url", String),  # the Facebook group, or the Yad2 search link
    # "facebook" or "yad2". Posts saved before Yad2 was added are empty, which means Facebook.
    Column("site", String),
    Column("text", Text),
    Column("images", JSON),
    # Text read from the images with OCR, saved the first time so re-cleaning
    # doesn't download and read every image again (Facebook image links also expire).
    Column("image_text", Text),
    # The listing exactly as the site gave it (Yad2's JSON). Empty for Facebook posts.
    Column("data", JSON),
    Column("first_seen_at", DateTime(timezone=True), nullable=False),
    Column("last_seen_at", DateTime(timezone=True), nullable=False),
)

apartments = Table(
    "apartments", metadata,
    Column("post_id", String, ForeignKey("raw_posts.post_id"), primary_key=True),
    Column("price", Integer),
    Column("rooms", Float),
    Column("size_sqm", Integer),
    Column("floor", Integer),
    Column("city", String),
    Column("neighborhood", String),
    Column("street", String),
    Column("house_number", Integer),
    Column("phone", String),
    Column("entry_date", String),
    Column("broker", Boolean),
    Column("features", String),
    Column("listing_type", String),
    Column("source", String),
    Column("parser", String),  # "regex", "ai" or "yad2": which method made this row. Empty = regex (older rows)
    Column("parsed_at", DateTime(timezone=True), nullable=False),
)

# Every answer the AI model gave (see parsing/ai_parser.py), so re-cleaning the same post with
# the same instructions and model costs nothing. The key holds the prompt version, the
# model and a fingerprint of the text, so a new prompt version asks the model again.
ai_extractions = Table(
    "ai_extractions", metadata,
    Column("cache_key", String, primary_key=True),
    Column("post_id", String),
    Column("prompt_version", String, nullable=False),
    Column("model", String, nullable=False),
    Column("response", JSON, nullable=False),  # the model's raw JSON answer, before the checks
    Column("created_at", DateTime(timezone=True), nullable=False),
)

scrape_runs = Table(
    "scrape_runs", metadata,
    Column("run_id", Integer, primary_key=True, autoincrement=True),
    Column("source", String),  # the group link, or the JSON file the posts came from
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("finished_at", DateTime(timezone=True)),
    Column("posts_found", Integer),
    Column("new_posts", Integer),
    Column("apartments_saved", Integer),
    Column("status", String),  # "ok" or "failed"
    # True when scrolling reached posts from an earlier run, False when it hit the scroll
    # limit first (posts may have been missed: a sign to run more often).
    Column("caught_up", Boolean),
    Column("error", Text),
)

alert_filters = Table(
    "alert_filters", metadata,
    Column("chat_id", String, primary_key=True),  # the Telegram chat that gets the alerts
    Column("max_price", Integer),
    Column("min_rooms", Float),
    Column("max_rooms", Float),
    Column("areas", JSON),       # neighborhoods or cities; empty means anywhere
    Column("features", JSON),    # must have all of these, e.g. ["parking", "elevator"]
    Column("no_broker", Boolean),
    Column("active", Boolean, nullable=False),  # True after /find, False after /stop
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

sent_alerts = Table(
    "sent_alerts", metadata,
    Column("chat_id", String, primary_key=True),
    Column("post_id", String, ForeignKey("raw_posts.post_id"), primary_key=True),
    Column("sent_at", DateTime(timezone=True), nullable=False),
)

APARTMENT_FIELDS = [column.name for column in apartments.columns if column.name not in ("post_id", "parsed_at")]


def now():
    return datetime.now(timezone.utc)


def database_url():
    """DATABASE_URL from the environment or `.env`, or the local SQLite file."""
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    return database_url_from(os.environ.get("DATABASE_URL", "").strip() or LOCAL_DATABASE)


def database_url_from(url):
    """Neon gives links that start with postgres:// or postgresql://.
    SQLAlchemy needs to be told to use the psycopg driver."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def connect(url=None, read_only=False):
    """Open the database and create the tables if they don't exist yet.

    read_only=True only opens it, without creating or changing anything: the
    public dashboard uses it, because its database user may only read.
    """
    url = url or database_url()
    if read_only:
        return create_engine(url, pool_pre_ping=True, pool_recycle=240)
    if url.startswith("sqlite:///"):
        os.makedirs(os.path.dirname(url[len("sqlite:///"):]) or ".", exist_ok=True)
    # Neon closes connections that sit idle for a few minutes (for example while
    # Chrome scrolls a big group). pool_pre_ping checks a connection before each
    # use and quietly opens a new one if the old one was closed.
    engine = create_engine(url, pool_pre_ping=True, pool_recycle=240)
    metadata.create_all(engine)
    drop_views(engine)  # PostgreSQL won't change a table while a view reads from it
    add_missing_columns(engine)
    create_views(engine)
    return engine


def add_missing_columns(engine):
    """Add columns that were added to the code after the table was first created.

    create_all() only creates tables that don't exist yet, so a database made
    by an older version (like house_number, added later) would miss the new
    column. New columns start out empty; `python main.py --reparse` fills them.
    """
    inspector = inspect(engine)
    with engine.begin() as connection:
        for table in metadata.sorted_tables:
            existing = {column["name"] for column in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name not in existing:
                    column_type = column.type.compile(dialect=engine.dialect)
                    connection.execute(text(f'ALTER TABLE {table.name} ADD COLUMN "{column.name}" {column_type}'))
                    print(f"Added new column {table.name}.{column.name}")


def create_views(engine):
    """(Re)build the views from db/sql/views/: each file is one SELECT, named after the file.

    They are dropped and created again every time, so a change to a .sql file
    (or a new column in a table) is picked up on the next run.
    """
    drop_views(engine)
    with engine.begin() as connection:
        # Alphabetical order, so a view is created after the views it reads from
        # (apartments_unique before quality_issues before rent_base before rent_by_rooms).
        for path in sorted(VIEWS_DIR.glob("*.sql")):
            connection.execute(text(f"CREATE VIEW {path.stem} AS\n{path.read_text(encoding='utf-8')}"))
    grant_dashboard_access(engine)


def grant_dashboard_access(engine):
    """Let the dashboard's read-only user read the summary views again.

    A dropped view loses its permissions, and the views are rebuilt on every run,
    so the permissions are given again each time. Only on PostgreSQL, and only
    when that user exists (it's created once by hand, see docs/DEPLOY.md).
    """
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as connection:
        exists = connection.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :role"), {"role": DASHBOARD_ROLE}
        ).first()
        if not exists:
            return
        for view in DASHBOARD_VIEWS:
            connection.execute(text(f"GRANT SELECT ON {view} TO {DASHBOARD_ROLE}"))
        columns = ", ".join(DASHBOARD_BASE_COLUMNS)
        connection.execute(text(f"GRANT SELECT ({columns}) ON rent_base TO {DASHBOARD_ROLE}"))


def drop_views(engine):
    """Remove the views, for example before dropping the tables they read from."""
    with engine.begin() as connection:
        # Reverse order: PostgreSQL won't drop a view while another view still reads from it.
        for path in sorted(VIEWS_DIR.glob("*.sql"), reverse=True):
            connection.execute(text(f"DROP VIEW IF EXISTS {path.stem}"))


def query_view(engine, name):
    """All rows of one view, as dicts."""
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(text(f"SELECT * FROM {name}")).mappings()]


def describe(engine):
    """Where the data is going, without printing the password."""
    return engine.url.render_as_string(hide_password=True)


def _insert(engine, table):
    """INSERT that can skip or update rows that already exist (works on SQLite and PostgreSQL)."""
    return (postgres_insert if engine.dialect.name == "postgresql" else sqlite_insert)(table)


def save_raw_posts(engine, posts, group_url=None):
    """Save scraped posts and return only the ones never seen before.

    Posts we already have are not duplicated: we only update when we last saw them.
    """
    if not posts:
        return []
    seen_at = now()
    unique = {str(post["id"]): post for post in posts}  # the same post can appear twice in one scrape
    with engine.begin() as connection:
        existing = set(connection.scalars(
            select(raw_posts.c.post_id).where(raw_posts.c.post_id.in_(list(unique)))
        ))
        rows = [
            {
                "post_id": post_id,
                "group_url": group_url,
                "site": post.get("site", "facebook"),
                "text": post.get("text", ""),
                "images": post.get("images", []),
                "data": post.get("data"),
                "first_seen_at": seen_at,
                "last_seen_at": seen_at,
            }
            for post_id, post in unique.items()
        ]
        statement = _insert(engine, raw_posts)
        connection.execute(
            statement.on_conflict_do_update(
                index_elements=["post_id"], set_={"last_seen_at": statement.excluded.last_seen_at}
            ),
            rows,
        )
    return [post for post_id, post in unique.items() if post_id not in existing]


def save_apartments(engine, records):
    """Save clean apartment records. A post parsed again replaces its old record."""
    if not records:
        return 0
    parsed_at = now()
    rows = [
        {"post_id": str(record["post_id"]), "parsed_at": parsed_at,
         **{field: record.get(field) for field in APARTMENT_FIELDS}}
        for record in records
    ]
    statement = _insert(engine, apartments)
    with engine.begin() as connection:
        connection.execute(
            statement.on_conflict_do_update(
                index_elements=["post_id"],
                set_={column: statement.excluded[column] for column in APARTMENT_FIELDS + ["parsed_at"]},
            ),
            rows,
        )
    return len(rows)


def delete_apartments(engine, post_ids):
    """Remove the apartment records of posts that are no longer apartments (after a re-clean).

    The raw posts stay, so a later rule change can bring them back.
    """
    post_ids = [str(post_id) for post_id in post_ids]
    if not post_ids:
        return 0
    with engine.begin() as connection:
        return connection.execute(apartments.delete().where(apartments.c.post_id.in_(post_ids))).rowcount


def load_raw_posts(engine):
    """All raw posts, in the same {"id", "text", "images", "site", "data"} shape the scrapers return."""
    with engine.connect() as connection:
        rows = connection.execute(select(raw_posts).order_by(raw_posts.c.first_seen_at)).mappings()
        return [
            {
                "id": row["post_id"],
                "text": row["text"] or "",
                # SQLite can hand JSON back as a string, PostgreSQL as a list.
                "images": json.loads(row["images"]) if isinstance(row["images"], str) else (row["images"] or []),
                "image_text": row["image_text"],
                "site": row["site"] or "facebook",
                "data": json.loads(row["data"]) if isinstance(row["data"], str) else row["data"],
            }
            for row in rows
        ]


def save_image_texts(engine, posts):
    """Remember the OCR text of posts that were just read, for the next re-clean."""
    rows = [{"id": str(post["id"]), "image_text": post["image_text"]}
            for post in posts if post.get("image_text") is not None]
    if not rows:
        return
    with engine.begin() as connection:
        connection.execute(
            raw_posts.update().where(raw_posts.c.post_id == bindparam("id")).values(image_text=bindparam("image_text")),
            rows,
        )


def load_ai_answers(engine, model, prompt_version):
    """Cached AI answers for this model and prompt version, as {cache key: answer}."""
    with engine.connect() as connection:
        rows = connection.execute(
            select(ai_extractions.c.cache_key, ai_extractions.c.response)
            .where(ai_extractions.c.model == model, ai_extractions.c.prompt_version == prompt_version)
        )
        return {key: json.loads(answer) if isinstance(answer, str) else answer for key, answer in rows}


def save_ai_answers(engine, answers):
    """Save new AI answers: a list of {"cache_key", "post_id", "prompt_version", "model", "response"}."""
    if not answers:
        return 0
    created_at = now()
    rows = [{**answer, "post_id": str(answer.get("post_id")), "created_at": created_at} for answer in answers]
    with engine.begin() as connection:
        connection.execute(_insert(engine, ai_extractions).on_conflict_do_nothing(index_elements=["cache_key"]), rows)
    return len(rows)


def start_run(engine, source=None):
    with engine.begin() as connection:
        result = connection.execute(scrape_runs.insert().values(source=source, started_at=now()))
        return result.inserted_primary_key[0]


def finish_run(engine, run_id, posts_found, new_posts, apartments_saved, error=None, caught_up=None):
    with engine.begin() as connection:
        connection.execute(
            scrape_runs.update().where(scrape_runs.c.run_id == run_id).values(
                finished_at=now(), posts_found=posts_found, new_posts=new_posts,
                apartments_saved=apartments_saved, status="failed" if error else "ok", error=error,
                caught_up=caught_up,
            )
        )


def load_alert_filters(engine, chat_id=None):
    """Every chat's alert filters (or just one chat's), as dicts. Lists come back as lists on SQLite too."""
    statement = select(alert_filters)
    if chat_id is not None:
        statement = statement.where(alert_filters.c.chat_id == str(chat_id))
    with engine.connect() as connection:
        rows = [dict(row) for row in connection.execute(statement).mappings()]
    for row in rows:
        for column in ("areas", "features"):
            value = row[column]
            row[column] = json.loads(value) if isinstance(value, str) else (value or [])
    return rows


def save_alert_filter(engine, chat_id, **changes):
    """Create a chat's filters, or change some of them. Returns the chat's filters after the change."""
    chat_id = str(chat_id)
    [current] = load_alert_filters(engine, chat_id) or [{
        "chat_id": chat_id, "max_price": None, "min_rooms": None, "max_rooms": None,
        "areas": [], "features": [], "no_broker": False, "active": False,  # until /find
    }]
    row = {**current, **changes, "updated_at": now()}
    statement = _insert(engine, alert_filters)
    with engine.begin() as connection:
        connection.execute(
            statement.on_conflict_do_update(
                index_elements=["chat_id"],
                set_={column: statement.excluded[column] for column in row if column != "chat_id"},
            ),
            [row],
        )
    return row


def recent_apartments_for_alerts(engine, since):
    """Apartments first posted after `since` that alerts may send, oldest first.

    They come from the rent_base view, so, like the statistics, each apartment
    appears once (a repost doesn't alert again), and rooms in shared flats,
    sublets, posts without a price and flagged values are left out.
    """
    statement = text(
        "SELECT b.*, r.group_url, r.text FROM rent_base b JOIN raw_posts r ON r.post_id = b.post_id "
        "WHERE b.first_posted_at >= :since ORDER BY b.first_posted_at, b.post_id"
    ).bindparams(bindparam("since", type_=DateTime(timezone=True)))
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(statement, {"since": since}).mappings()]


def sent_post_ids(engine, chat_id):
    with engine.connect() as connection:
        return set(connection.scalars(select(sent_alerts.c.post_id).where(sent_alerts.c.chat_id == str(chat_id))))


def mark_alert_sent(engine, chat_id, post_id):
    with engine.begin() as connection:
        connection.execute(sent_alerts.insert().values(chat_id=str(chat_id), post_id=str(post_id), sent_at=now()))


def visited_groups(engine):
    """Groups collected successfully at least once before."""
    with engine.connect() as connection:
        return set(connection.scalars(select(scrape_runs.c.source).where(scrape_runs.c.status == "ok")))


def known_post_ids(engine):
    """Ids of every post already saved, so the scraper knows when to stop scrolling."""
    with engine.connect() as connection:
        return set(connection.scalars(select(raw_posts.c.post_id)))


def count_rows(engine):
    """How many rows each table has, for a short summary at the end of a run."""
    site = func.coalesce(raw_posts.c.site, "facebook")
    with engine.connect() as connection:
        return {
            table.name: connection.scalar(select(func.count()).select_from(table))
            for table in (raw_posts, apartments, scrape_runs)
        } | {
            "apartments_unique": connection.scalar(text("SELECT COUNT(*) FROM apartments_unique")),
            "posts_by_site": dict(connection.execute(select(site, func.count()).group_by(site)).all()),
        }
