from datetime import timedelta

import pytest

import alerts
import database
from tests.test_database import engine, save  # noqa: F401 (engine is a pytest fixture)


class FakeTelegram:
    """Stands in for the Telegram API: holds the messages people "sent" and records the replies."""

    def __init__(self, messages=()):
        self.updates = [{"update_id": number, "message": {"chat": {"id": chat_id}, "text": text}}
                        for number, (chat_id, text) in enumerate(messages, start=1)]
        self.sent = []

    def get_updates(self, offset=None, wait_seconds=0):
        if offset is not None:
            self.updates = [update for update in self.updates if update["update_id"] >= offset]
        return list(self.updates)

    def send_message(self, chat_id, text):
        self.sent.append((str(chat_id), text))

    def texts(self, chat_id):
        return [text for chat, text in self.sent if chat == str(chat_id)]


@pytest.fixture(autouse=True)
def anyone_may_use_the_bot(monkeypatch):
    monkeypatch.delenv("TELEGRAM_ALLOWED_CHATS", raising=False)


# ---------- Commands ----------

@pytest.mark.parametrize("text, changes", [
    ("/price 6,500", {"max_price": 6500}),
    ("/price off", {"max_price": None}),
    ("/rooms 3", {"min_rooms": 3, "max_rooms": 3}),
    ("/rooms 3.5-2", {"min_rooms": 2, "max_rooms": 3.5}),
    ("/area פלורנטין, לב תל אביב, רמת גן", {"areas": ["פלורנטין", "לב העיר", "רמת גן"]}),  # a spelling variant
    ("/need parking ממ\"ד, Elevator", {"features": ["parking", "safe_room", "elevator"]}),
    ("/nobroker on", {"no_broker": True}),
    ("/stop", {"active": False}),
    ("/find", {"active": True}),
    ("/price@MyRentBot 5000", {"max_price": 5000}),  # how commands look in a group chat
])
def test_commands_change_the_filters(text, changes):
    assert alerts.parse_command(text)[0] == changes


@pytest.mark.parametrize("text", ["/price cheap", "/rooms many", "/area נרניה", "/need jacuzzi", "/hello"])
def test_unclear_commands_get_a_helpful_answer(text):
    with pytest.raises(ValueError):
        alerts.parse_command(text)


def test_commands_are_saved_and_answered(engine):  # noqa: F811
    telegram = FakeTelegram([(42, "/start"), (42, "/price 7000"), (42, "/rooms 2-3"), (42, "/oops")])

    assert alerts.read_commands(engine, telegram) == []  # nobody sent /find yet

    [filters] = database.load_alert_filters(engine)
    assert (filters["max_price"], filters["min_rooms"], filters["max_rooms"]) == (7000, 2, 3)
    assert filters["active"] is False  # alerts start only after /find
    replies = telegram.texts(42)
    assert "Your chat id: 42" in replies[0]
    assert replies[2] == "Saved. Your search: up to 7,000 ₪; 2 to 3 rooms.\nSend /find when you're done."
    assert "/help" in replies[3]
    assert telegram.get_updates() == []  # confirmed, so they aren't handled again next run

    telegram = FakeTelegram([(42, "/find")])
    assert alerts.read_commands(engine, telegram) == ["42"]
    assert database.load_alert_filters(engine)[0]["active"] is True
    assert "Searching now" in telegram.texts(42)[0]


def test_whole_search_in_one_message(engine):  # noqa: F811
    telegram = FakeTelegram([(42, "/price 7000\n/rooms 2-3\n/area לב העיר\n/find")])

    assert alerts.read_commands(engine, telegram) == ["42"]
    [filters] = database.load_alert_filters(engine)
    assert (filters["max_price"], filters["max_rooms"], filters["areas"], filters["active"]) == (7000, 3, ["לב העיר"], True)
    [reply] = telegram.texts(42)  # one answer for the whole message
    assert reply.startswith("Your search: up to 7,000 ₪; 2 to 3 rooms; in לב העיר.\nSearching now")


def test_find_without_any_filter_asks_for_one(engine):  # noqa: F811
    telegram = FakeTelegram([(42, "/find")])
    assert alerts.read_commands(engine, telegram) == []
    assert "Set at least one filter first" in telegram.texts(42)[0]


def test_stop_pauses_the_alerts(engine):  # noqa: F811
    telegram = FakeTelegram([(42, "/price 7000\n/find"), (42, "/stop")])
    alerts.read_commands(engine, telegram)
    assert database.load_alert_filters(engine)[0]["active"] is False
    assert telegram.texts(42)[-1] == "Alerts paused. Send /find to turn them back on."


def test_private_bot_only_answers_allowed_chats(engine, monkeypatch):  # noqa: F811
    monkeypatch.setenv("TELEGRAM_ALLOWED_CHATS", "1, 2")
    telegram = FakeTelegram([(1, "/price 5000\n/find"), (3, "/price 5000\n/find")])

    assert alerts.read_commands(engine, telegram) == ["1"]
    assert telegram.texts(3) == ["Sorry, this bot is private. Your chat id is 3."]


# ---------- Matching and sending ----------

FLORENTIN = {"price": 6000, "rooms": 3, "neighborhood": "פלורנטין", "city": "תל אביב",
             "features": "parking, balcony", "broker": False}


@pytest.mark.parametrize("filters, expected", [
    ({}, True),
    ({"max_price": 6000}, True),
    ({"max_price": 5999}, False),
    ({"min_rooms": 2, "max_rooms": 3}, True),
    ({"min_rooms": 3.5, "max_rooms": 4}, False),
    ({"areas": ["לב העיר", "פלורנטין"]}, True),
    ({"areas": ["תל אביב"]}, True),  # a city matches every neighborhood in it
    ({"areas": ["נווה צדק"]}, False),
    ({"features": ["parking"]}, True),
    ({"features": ["parking", "elevator"]}, False),
    ({"no_broker": True}, True),
])
def test_matching(filters, expected):
    assert alerts.matches(FLORENTIN, filters) is expected


def test_no_broker_filter_skips_posts_where_the_broker_is_unknown():
    assert not alerts.matches({**FLORENTIN, "broker": None}, {"no_broker": True})


def test_new_matching_apartments_are_sent_once(engine):  # noqa: F811
    database.save_alert_filter(engine, 42, max_price=7000, areas=["פלורנטין"], active=True)
    save(engine, "111", "דירה בפלורנטין", group="https://www.facebook.com/groups/telaviv/",
         phone="054-1111111", **FLORENTIN)
    save(engine, "2", "יקר מדי", phone="054-2222222", **{**FLORENTIN, "price": 9000})
    save(engine, "3", "חדר בדירת שותפים", phone="054-3333333", **{**FLORENTIN, "listing_type": "room"})
    save(engine, "4", "שוב אותה דירה", phone="054-1111111", **FLORENTIN)  # a repost of post 111
    save(engine, "5", "מחיר משוגע", phone="054-5555555", **{**FLORENTIN, "price": 1200, "size_sqm": 5})  # flagged

    telegram = FakeTelegram()
    assert alerts.send_alerts(engine, telegram) == 1
    [(chat_id, text)] = telegram.sent
    assert chat_id == "42"
    assert text.splitlines()[0] == "🏠 3 rooms, 6,000 ₪"
    assert "https://www.facebook.com/groups/telaviv/posts/111" in text
    assert "Phone: 054-1111111" in text

    assert alerts.send_alerts(engine, telegram) == 0  # not sent again on the next run


def test_paused_chats_and_old_apartments_get_nothing(engine, monkeypatch):  # noqa: F811
    database.save_alert_filter(engine, 1, active=False)
    database.save_alert_filter(engine, 2, max_price=9000, active=True)
    save(engine, "1", "דירה", phone="054-1111111", **FLORENTIN)

    in_three_days = database.now() + timedelta(days=alerts.ALERT_WINDOW_DAYS + 1)
    monkeypatch.setattr(database, "now", lambda: in_three_days)
    telegram = FakeTelegram()
    assert alerts.send_alerts(engine, telegram) == 0  # chat 1 is paused, and the post is too old for chat 2


def test_a_wide_new_search_gets_only_the_newest_matches(engine, monkeypatch):  # noqa: F811
    monkeypatch.setattr(alerts, "MAX_ALERTS_PER_RUN", 2)
    database.save_alert_filter(engine, 42, max_price=9000, active=True)
    for number in range(5):
        save(engine, str(number), f"דירה {number}", phone=f"054-000000{number}", **FLORENTIN)

    telegram = FakeTelegram()
    assert alerts.send_alerts(engine, telegram) == 2
    assert "3 more older matches are waiting" in telegram.texts(42)[-1]
    assert alerts.send_alerts(engine, telegram) == 2  # the waiting ones come on the next runs
    assert alerts.send_alerts(engine, telegram) == 1
    assert alerts.send_alerts(engine, telegram) == 0

def test_without_a_token_alerts_are_off(engine, monkeypatch, capsys):  # noqa: F811
    monkeypatch.setattr(alerts, "telegram_from_env", lambda: None)
    alerts.run_once(engine)
    assert "Alerts: off" in capsys.readouterr().out


@pytest.mark.parametrize("raw", ["123456:ABC-def_ghi", " <123456:ABC-def_ghi> ", '"123456:ABC-def_ghi"',
                                 "bot123456:ABC-def_ghi", "123456:ABC-def_\nghi"])
def test_copy_paste_extras_are_removed_from_the_token(raw):
    assert alerts.clean_token(raw) == "123456:ABC-def_ghi"


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def json(self):
        return self.body


def test_a_wrong_token_gets_a_clear_message():
    with pytest.raises(RuntimeError, match="Telegram doesn't know this bot token"):
        alerts.Telegram._result("getMe", FakeResponse({"ok": False, "error_code": 404, "description": "Not Found"}))


def test_a_chat_without_any_filter_gets_nothing(engine):  # noqa: F811
    telegram = FakeTelegram([(42, "/start")])
    alerts.read_commands(engine, telegram)
    save(engine, "1", "דירה", phone="054-1111111", **FLORENTIN)

    assert alerts.send_alerts(engine, telegram) == 0
    assert "No search set yet" in alerts.describe_filters(database.load_alert_filters(engine)[0])


def test_find_with_no_matches_says_so(engine):  # noqa: F811
    database.save_alert_filter(engine, 42, max_price=3000, active=True)
    save(engine, "1", "דירה", phone="054-1111111", **FLORENTIN)

    telegram = FakeTelegram()
    assert alerts.send_alerts(engine, telegram, chat_ids={"42"}) == 0
    assert telegram.texts(42) == ["Nothing new matches yet. 1 apartments were posted in the last 2 days and none "
                                  "fit your search. I'll check again after every scrape."]
    assert alerts.send_alerts(engine, FakeTelegram()) == 0  # a scheduled run stays quiet


def test_help_is_left_out_when_the_message_also_has_a_search(engine):  # noqa: F811
    telegram = FakeTelegram([(42, "/start\n/price 7000\n/find")])
    alerts.read_commands(engine, telegram)
    [reply] = telegram.texts(42)
    assert reply.startswith("Your search: up to 7,000 ₪.")


def test_yad2_alert_links_to_the_listing():
    apartment = {"post_id": "yad2-abc123", "group_url": "https://www.yad2.co.il/realestate/rent?city=5000",
                 "price": 7800, "rooms": 3, "text": "דירה להשכרה"}
    assert alerts.post_link(apartment) == "https://www.yad2.co.il/realestate/item/abc123"
    assert "https://www.yad2.co.il/realestate/item/abc123" in alerts.format_alert(apartment)


def test_the_owner_is_warned_when_facebook_logs_out(monkeypatch):
    telegram = FakeTelegram()
    monkeypatch.setattr(alerts, "telegram_from_env", lambda: telegram)
    monkeypatch.setenv("TELEGRAM_ALLOWED_CHATS", "1, 2")
    monkeypatch.setenv("TELEGRAM_OWNER_CHAT", "1")
    alerts.tell_owner("Facebook logged out the scraper's Chrome profile.")
    assert [chat for chat, _ in telegram.sent] == ["1"]


def test_without_an_owner_chat_the_allowed_chats_are_warned(monkeypatch):
    telegram = FakeTelegram()
    monkeypatch.setattr(alerts, "telegram_from_env", lambda: telegram)
    monkeypatch.setenv("TELEGRAM_ALLOWED_CHATS", "1, 2")
    monkeypatch.delenv("TELEGRAM_OWNER_CHAT", raising=False)
    alerts.tell_owner("Facebook logged out")
    assert sorted(chat for chat, _ in telegram.sent) == ["1", "2"]
