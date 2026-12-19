"""
Dashboard of Tel Aviv rents, built on the SQL views in db/sql/views/rent_*.sql.

Run it with:
    streamlit run dashboard/app.py

It reads the same database as main.py (Neon when DATABASE_URL is set in .env,
otherwise the local SQLite file), so it shows whatever the pipeline has collected.

It only reads: it never creates or changes tables, so the online version can log in
as a read-only database user that sees summaries only (see docs/DEPLOY.md).
"""

import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # the project folder, so "db" can be imported
from db import database  # noqa: E402

# Columns that hold numbers. PostgreSQL returns some of them as Decimal, which charts can't plot.
NUMBER_COLUMNS = ["price", "rooms", "size_sqm", "listings", "median_price", "avg_rooms", "avg_price_per_sqm"]
DAYS_FOR_A_TREND = 28
# A typical rent from fewer apartments than this is decided by one or two flats
# (or one wrong price), so those groups are left off the charts.
MIN_APARTMENTS = 10


@st.cache_resource
def get_engine():
    return database.connect(read_only=True)


@st.cache_data(ttl=600)  # read the database again at most every 10 minutes
def load(view, columns="*"):
    """One SQL view as a table (with its columns even when it has no rows)."""
    table = pd.read_sql(text(f"SELECT {columns} FROM {view}"), get_engine())
    for column in NUMBER_COLUMNS:
        if column in table.columns:
            table[column] = pd.to_numeric(table[column])
    return table


def shekels(value):
    return f"{value:,.0f} ₪"


def rooms_label(rooms):
    return f"{rooms:g}"


def enough(table):
    """Only the groups with at least MIN_APARTMENTS apartments."""
    return table[table["listings"] >= MIN_APARTMENTS].copy()


def hidden_note(table, shown, what):
    hidden = len(table) - len(shown)
    if hidden:
        st.caption(f"{hidden} {what}{'s' if hidden > 1 else ''} with fewer than {MIN_APARTMENTS} apartments "
                   f"{'are' if hidden > 1 else 'is'} not shown.")


st.set_page_config(page_title="Tel Aviv rents", page_icon="🏠", layout="wide")
st.title("What does renting in Tel Aviv cost?")
st.caption(
    "Apartment-for-rent posts from Facebook groups and Yad2, collected a few times a day, "
    "cleaned from free Hebrew text (and photos) into structured data."
)

try:
    # Only the two columns the page needs: rent_base also has phone numbers and post texts.
    base = load("rent_base", ", ".join(database.DASHBOARD_BASE_COLUMNS))
except Exception:
    st.error("The database can't be reached right now. Please try again in a minute.")
    st.caption("Running it on your own computer? Run `python main.py` once first, so the tables exist.")
    st.stop()
if base.empty:
    st.info("No apartments with a price yet. Run `python main.py` to collect some posts, then reload this page.")
    st.stop()

first_day = pd.to_datetime(base["first_posted_at"]).min()
last_day = pd.to_datetime(base["first_posted_at"]).max()
days = (last_day - first_day).days + 1

col1, col2, col3 = st.columns(3)
col1.metric("Apartments", f"{len(base):,}")
col2.metric("Typical rent", shekels(base["price"].median()))
col3.metric("Days of posts", days, help=f"{first_day:%d %b %Y} to {last_day:%d %b %Y}")
st.caption(
    "Each apartment counts once, even when it was posted in several groups. Only whole apartments are "
    "included: rooms in shared flats, sublets and values that look wrong are left out. \"Typical rent\" is "
    "the median, the middle price, so a few luxury flats don't push it up."
)

# --- By rooms -----------------------------------------------------------------
st.header("Rent by number of rooms")
all_rooms = load("rent_by_rooms")
by_rooms = enough(all_rooms).sort_values("rooms")
by_rooms["label"] = by_rooms["rooms"].map(rooms_label)
room_order = list(by_rooms["label"])

left, right = st.columns(2)
rent_bars = alt.Chart(by_rooms).mark_bar().encode(
    x=alt.X("label:N", sort=room_order, title="Rooms", axis=alt.Axis(labelAngle=0)),
    y=alt.Y("median_price:Q", title="Typical rent (₪ a month)"),
    tooltip=[alt.Tooltip("label:N", title="Rooms"),
             alt.Tooltip("median_price:Q", title="Typical rent", format=",.0f"),
             alt.Tooltip("listings:Q", title="Apartments")],
)
left.altair_chart(
    (rent_bars + rent_bars.mark_text(dy=-8, color="gray").encode(text="listings:Q"))
    .properties(title="Typical monthly rent (number of apartments above each bar)"),
    width="stretch",
)
right.altair_chart(
    alt.Chart(by_rooms.dropna(subset=["avg_price_per_sqm"])).mark_bar().encode(
        x=alt.X("label:N", sort=room_order, title="Rooms", axis=alt.Axis(labelAngle=0)),
        y=alt.Y("avg_price_per_sqm:Q", title="₪ per m² a month"),
        tooltip=[alt.Tooltip("label:N", title="Rooms"),
                 alt.Tooltip("avg_price_per_sqm:Q", title="₪ per m²", format=",.0f")],
    ).properties(title="Average rent per m²"),
    width="stretch",
)
hidden_note(all_rooms, by_rooms, "room count")

# --- By neighborhood ------------------------------------------------------------
st.header("Rent by neighborhood")
all_neighborhoods = load("rent_by_neighborhood")
neighborhoods = enough(all_neighborhoods).sort_values("median_price", ascending=False)
neighborhoods["bar_label"] = [f"{shekels(price)} · {count} apartments"
                              for price, count in zip(neighborhoods["median_price"], neighborhoods["listings"])]
neighborhood_bars = alt.Chart(neighborhoods).mark_bar().encode(
    y=alt.Y("neighborhood:N", sort="-x", title=None),
    x=alt.X("median_price:Q", title="Typical rent (₪ a month)"),
    tooltip=[alt.Tooltip("neighborhood:N", title="Neighborhood"),
             alt.Tooltip("median_price:Q", title="Typical rent", format=",.0f"),
             alt.Tooltip("avg_rooms:Q", title="Average rooms"),
             alt.Tooltip("avg_price_per_sqm:Q", title="₪ per m²", format=",.0f"),
             alt.Tooltip("listings:Q", title="Apartments")],
)
st.altair_chart(
    neighborhood_bars + neighborhood_bars.mark_text(align="left", dx=4, color="gray").encode(text="bar_label:N"),
    width="stretch",
)
hidden_note(all_neighborhoods, neighborhoods, "neighborhood")
st.caption("Neighborhoods have different flat sizes, so compare the average rooms and the rent per m² too.")
st.dataframe(
    neighborhoods[["neighborhood", "listings", "median_price", "avg_rooms", "avg_price_per_sqm"]],
    hide_index=True,
    width="stretch",
    column_config={
        "neighborhood": "Neighborhood",
        "listings": "Apartments",
        "median_price": st.column_config.NumberColumn("Typical rent", format="%,d ₪"),
        "avg_rooms": st.column_config.NumberColumn("Average rooms", format="%.1f"),
        "avg_price_per_sqm": st.column_config.NumberColumn("₪ per m²", format="%,d ₪"),
    },
)

# --- Broker ---------------------------------------------------------------------
st.header("With a broker or without one")
all_broker = load("rent_by_broker")
by_broker = enough(all_broker).sort_values("rooms")
by_broker["label"] = by_broker["rooms"].map(rooms_label)
broker_bars = alt.Chart(by_broker).mark_bar().encode(
    x=alt.X("label:N", sort=room_order, title="Rooms", axis=alt.Axis(labelAngle=0)),
    xOffset=alt.XOffset("broker:N", sort=["no broker", "broker", "not said"]),
    y=alt.Y("median_price:Q", title="Typical rent (₪ a month)"),
    color=alt.Color("broker:N", title=None, scale=alt.Scale(
        domain=["no broker", "broker", "not said"], range=["#1f77b4", "#ff7f0e", "#c7c7c7"])),
    tooltip=[alt.Tooltip("label:N", title="Rooms"), alt.Tooltip("broker:N", title="Broker"),
             alt.Tooltip("median_price:Q", title="Typical rent", format=",.0f"),
             alt.Tooltip("listings:Q", title="Apartments")],
)
st.altair_chart(
    broker_bars + broker_bars.mark_text(dy=-8, color="gray").encode(text="listings:Q"),
    width="stretch",
)
st.caption("Compared at the same number of rooms. Posts that don't say either way are shown separately. "
           "The number above each bar is how many apartments it is based on.")
hidden_note(all_broker, by_broker, "group")

# --- Over time ------------------------------------------------------------------
st.header("New apartments each day")
by_day = load("rent_by_day")
by_day["day"] = pd.to_datetime(by_day["day"])
by_day = by_day.sort_values("day")
st.caption(
    "Counted by the day an apartment was first seen. The collector runs on a laptop about three times a day, "
    "so a day with few or no apartments usually means the laptop was off or offline that day, not that nothing was posted."
)
left, right = st.columns(2)
left.altair_chart(
    alt.Chart(by_day).mark_bar().encode(
        x=alt.X("day:T", title=None),
        y=alt.Y("listings:Q", title="Apartments first posted"),
        tooltip=[alt.Tooltip("day:T", title="Day"), alt.Tooltip("listings:Q", title="Apartments")],
    ),
    width="stretch",
)
right.altair_chart(
    alt.Chart(by_day).mark_line(point=True).encode(
        x=alt.X("day:T", title=None),
        y=alt.Y("median_price:Q", title="Typical rent (₪ a month)", scale=alt.Scale(zero=False)),
        tooltip=[alt.Tooltip("day:T", title="Day"),
                 alt.Tooltip("median_price:Q", title="Typical rent", format=",.0f")],
    ),
    width="stretch",
)
if days < DAYS_FOR_A_TREND:
    st.caption("A few weeks is too short to call a trend: the typical rent each day depends on which flats were posted that day.")

st.divider()
st.caption(
    "How it's made: Selenium and Yad2 collect posts → a Claude AI model (or the regex baseline) and OCR pull out price, rooms, size and "
    "place → PostgreSQL (Neon) → SQL views remove duplicates and compute the medians → this Streamlit page."
)
