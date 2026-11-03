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
    yield AppTest.from_file("../dashboard.py", default_timeout=30)
    st.cache_resource.clear()
    st.cache_data.clear()


def test_dashboard_shows_the_rent_statistics(engine, dashboard):  # noqa: F811
    for post_id, price, broker in [("1", 6000, True), ("2", 7000, False), ("3", 8000, None)]:
        save(engine, post_id, post_id, phone=f"054-000000{post_id}", price=price, rooms=3, size_sqm=70,
             neighborhood="פלורנטין", city="תל אביב", broker=broker)

    dashboard.run()

    assert not dashboard.exception
    assert [metric.value for metric in dashboard.metric] == ["3", "7,000 ₪", "1"]
    assert [header.value for header in dashboard.header] == [
        "Rent by number of rooms", "Rent by neighborhood", "With a broker or without one", "New apartments each day"]
    assert list(dashboard.dataframe[0].value["neighborhood"]) == ["פלורנטין"]


def test_dashboard_without_data_says_what_to_do(dashboard):
    dashboard.run()

    assert not dashboard.exception
    assert "python main.py" in dashboard.info[0].value
