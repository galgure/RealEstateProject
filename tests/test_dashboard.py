import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from tests.test_database import engine, save  # noqa: F401 (engine is a pytest fixture)


@pytest.fixture
def dashboard(engine, monkeypatch):  # noqa: F811
    """The dashboard, reading the test database."""
    monkeypatch.setenv("DATABASE_URL", engine.url.render_as_string(hide_password=False))
    st.cache_resource.clear()
    st.cache_data.clear()
    yield AppTest.from_file("../dashboard/app.py", default_timeout=30)
    st.cache_resource.clear()
    st.cache_data.clear()


def test_dashboard_shows_the_rent_statistics(engine, dashboard):  # noqa: F811
    # Ten 3-room apartments in Florentin (6,000 to 7,800) and three in Neve Tzedek.
    for number in range(10):
        save(engine, f"f{number}", f"f{number}", phone=f"054-00000{number:02d}", price=6000 + number * 200, rooms=3,
             size_sqm=70, neighborhood="פלורנטין", city="תל אביב", broker=True)
    for number in range(3):
        save(engine, f"n{number}", f"n{number}", phone=f"054-00001{number:02d}", price=12000, rooms=3,
             size_sqm=70, neighborhood="נווה צדק", city="תל אביב", broker=True)

    dashboard.run()

    assert not dashboard.exception
    assert [metric.value for metric in dashboard.metric] == ["13", "7,200 ₪", "1"]
    assert [header.value for header in dashboard.header] == [
        "Rent by number of rooms", "Rent by neighborhood", "With a broker or without one", "New apartments each day"]
    # Neve Tzedek has fewer than 10 apartments, so it is left out and a note says so.
    assert list(dashboard.dataframe[0].value["neighborhood"]) == ["פלורנטין"]
    assert any("1 neighborhood with fewer than 10 apartments is not shown" in caption.value for caption in dashboard.caption)


def test_dashboard_without_data_says_what_to_do(dashboard):
    dashboard.run()

    assert not dashboard.exception
    assert "python main.py" in dashboard.info[0].value
