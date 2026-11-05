"""
Telegram alerts: send a message when a new apartment matches someone's search.

How it works, with no server running all the time:
1. Each pipeline run (python main.py) first reads the messages people sent the
   bot since the last run (/price 6500, /rooms 2-3, ...), saves their filters
   in the alert_filters table, and answers them.
2. After the new posts are cleaned, it checks the apartments first posted in the
   last ALERT_WINDOW_DAYS days against every chat's filters, and sends each match
   that wasn't sent to that chat before (sent_alerts remembers what was sent).

Because the Mac scrapes about three times a day, an alert arrives at the next
run, not the minute the post goes up. While setting up the filters,
`python main.py --bot` answers right away and sends matches immediately.

Setup: create a bot with @BotFather in Telegram and put its token in `.env`:
    TELEGRAM_BOT_TOKEN=123456:ABC...
Optionally limit who can use the bot (the posts include phone numbers):
    TELEGRAM_ALLOWED_CHATS=111111111,222222222
Send /start to your bot to see your chat id.
"""

import os
import re
from datetime import timedelta

import requests

import database
from apartment_parser import FEATURE_KEYWORDS, KNOWN_CITIES, TEL_AVIV_NEIGHBORHOODS

ALERT_WINDOW_DAYS = 2  # a new filter also gets the matches from the last 2 days
MAX_ALERTS_PER_RUN = 10  # per chat, so a wide new filter doesn't send 80 messages at once

FEATURE_NAMES = {
    "parking": "parking", "balcony": "balcony", "safe_room": "safe room (mamad)", "elevator": "elevator",
    "furnished": "furnished", "air_conditioning": "air conditioning", "pets_allowed": "pets allowed",
}
# Words people may type for each feature: the English name or the Hebrew words the parser looks for.
FEATURE_WORDS = {word: feature for feature, words in FEATURE_KEYWORDS.items() for word in [feature, *words]}
FEATURE_WORDS |= {"mamad": "safe_room", "ac": "air_conditioning", "pets": "pets_allowed"}

HELP = """Hi! I send new Tel Aviv apartments for rent that match your search.

Set your search (send "off" to clear one, e.g. /price off):
/price 6500 - highest rent in ₪
/rooms 2-3 - number of rooms (or just /rooms 3)
/area פלורנטין, לב העיר - neighborhoods or cities, separated by commas
/need parking, elevator - must have all of these ({features})
/nobroker on - only apartments without a broker
Alerts start once you set at least one of these.

/show - your current search
/stop - pause the alerts, /start to turn them back on

Your chat id: {chat_id}"""


class Telegram:
    """The few Telegram Bot API calls we need (https://core.telegram.org/bots/api)."""

    def __init__(self, token):
        self.base_url = f"https://api.telegram.org/bot{token}/"

    def _call(self, method, **params):
        return self._result(method, requests.post(self.base_url + method, json=params, timeout=30))

    @staticmethod
    def _result(method, response):
        result = response.json()
        if result.get("error_code") in (401, 404):  # Telegram's answer to a token it doesn't know
            raise RuntimeError(BAD_TOKEN)
        if not result.get("ok"):
            raise RuntimeError(f"Telegram {method} failed: {result.get('description')}")
        return result["result"]

    def get_me(self):
        """The bot's own details; a cheap way to check the token works."""
        return self._call("getMe")

    def get_updates(self, offset=None, wait_seconds=0):
        """Messages sent to the bot that weren't confirmed yet. Telegram keeps them for 24 hours."""
        params = {"timeout": wait_seconds, "allowed_updates": ["message"]}
        if offset is not None:
            params["offset"] = offset
        response = requests.post(self.base_url + "getUpdates", json=params, timeout=wait_seconds + 30)
        return self._result("getUpdates", response)

    def send_message(self, chat_id, text):
        self._call("sendMessage", chat_id=chat_id, text=text, disable_web_page_preview=True)


BAD_TOKEN = ("Telegram doesn't know this bot token. Check the TELEGRAM_BOT_TOKEN line in .env: it should look like "
             "TELEGRAM_BOT_TOKEN=1234567890:AAH... on one line, with no spaces, quotes or <> around it. "
             "To copy it again, send /token to @BotFather in Telegram.")


def clean_token(token):
    """Forgive the usual copy-paste extras: spaces, quotes, <brackets>, or a "bot" in front."""
    token = re.sub(r"\s", "", token or "").strip("\"'<>")
    return token[3:] if token.lower().startswith("bot") else token


def telegram_from_env():
    """A Telegram client if TELEGRAM_BOT_TOKEN is set (in the environment or .env), else None."""
    database.database_url()  # loads .env
    token = clean_token(os.environ.get("TELEGRAM_BOT_TOKEN", ""))
    return Telegram(token) if token else None


def allowed_chats():
    """Chat ids allowed to use the bot, or None if anyone may."""
    value = os.environ.get("TELEGRAM_ALLOWED_CHATS", "").strip()
    return {chat.strip() for chat in value.split(",") if chat.strip()} or None


# ---------- Reading the commands people send the bot ----------

KNOWN_AREAS = {variant: name for variant, name in TEL_AVIV_NEIGHBORHOODS} | {city: city for city in KNOWN_CITIES}


def _number(value):
    return float(value.replace(",", ""))


def parse_command(text):
    """Turn one message into (changes to the filters, reply). Raises ValueError with a helpful message."""
    command, _, value = text.strip().partition(" ")
    command = command.split("@")[0].lower()  # "/price@MyBot" in group chats
    value = value.strip()
    clear = value.lower() in ("off", "any", "clear", "none")

    if command == "/price":
        if clear:
            return {"max_price": None}, "Any price."
        if not re.fullmatch(r"[\d,]+", value):
            raise ValueError("Send the highest rent as a number, e.g. /price 6500")
        price = int(_number(value))
        return {"max_price": price}, f"Up to {price:,} ₪."

    if command == "/rooms":
        if clear:
            return {"min_rooms": None, "max_rooms": None}, "Any number of rooms."
        match = re.fullmatch(r"(\d+(?:\.5)?)\s*(?:-\s*(\d+(?:\.5)?))?", value)
        if not match:
            raise ValueError("Send the rooms like /rooms 3 or /rooms 2-3.5")
        low = float(match.group(1))
        high = float(match.group(2) or low)
        low, high = min(low, high), max(low, high)
        return {"min_rooms": low, "max_rooms": high}, f"{low:g} to {high:g} rooms."

    if command == "/area":
        if clear:
            return {"areas": []}, "Anywhere."
        areas, unknown = [], []
        for word in filter(None, (part.strip() for part in value.split(","))):
            if word in KNOWN_AREAS:
                areas.append(KNOWN_AREAS[word])
            else:
                unknown.append(word)
        if unknown:
            raise ValueError(f"I don't know {', '.join(unknown)}. Write the neighborhood or city in Hebrew, "
                             "e.g. /area פלורנטין, לב העיר")
        if not areas:
            raise ValueError("Send at least one neighborhood, e.g. /area פלורנטין")
        areas = list(dict.fromkeys(areas))
        return {"areas": areas}, f"Only in {', '.join(areas)}."

    if command == "/need":
        if clear:
            return {"features": []}, "No must-haves."
        features, unknown = [], []
        for word in filter(None, (part.strip() for part in re.split(r"[,\s]+", value))):
            if word.lower() in FEATURE_WORDS:
                features.append(FEATURE_WORDS[word.lower()])
            else:
                unknown.append(word)
        if unknown or not features:
            raise ValueError(f"I know these: {', '.join(FEATURE_NAMES)}. E.g. /need parking, elevator")
        features = list(dict.fromkeys(features))
        return {"features": features}, f"Must have: {', '.join(FEATURE_NAMES[f] for f in features)}."

    if command == "/nobroker":
        if value.lower() in ("on", "yes", ""):
            return {"no_broker": True}, "Only apartments without a broker."
        if value.lower() in ("off", "no"):
            return {"no_broker": False}, "With or without a broker."
        raise ValueError("Send /nobroker on or /nobroker off")

    if command == "/stop":
        return {"active": False}, "Alerts paused. Send /start to turn them back on."

    if command in ("/start", "/help"):
        return ({"active": True} if command == "/start" else {}), None  # the reply is the help text

    if command == "/show":
        return {}, None

    raise ValueError("I didn't get that. Send /help to see what I understand.")


def has_search(filters):
    """True once the chat set at least one filter. A fresh /start alone would match every apartment."""
    return bool(filters.get("max_price") or filters.get("min_rooms") is not None or filters.get("areas")
                or filters.get("features") or filters.get("no_broker"))


def describe_filters(filters):
    """A short summary of a chat's search, for /show."""
    if not filters.get("active", True):
        return "Alerts are paused (send /start to turn them on)."
    parts = []
    if filters.get("max_price"):
        parts.append(f"up to {filters['max_price']:,} ₪")
    if filters.get("min_rooms") is not None:
        low, high = filters["min_rooms"], filters["max_rooms"]
        parts.append(f"{low:g} rooms" if low == high else f"{low:g} to {high:g} rooms")
    if filters.get("areas"):
        parts.append("in " + ", ".join(filters["areas"]))
    if filters.get("features"):
        parts.append("with " + ", ".join(FEATURE_NAMES[f] for f in filters["features"]))
    if filters.get("no_broker"):
        parts.append("no broker")
    if not parts:
        return "No search set yet. Set at least one filter (e.g. /price 6500) to start getting apartments."
    return "Your search: " + "; ".join(parts) + "."


def handle_message(engine, telegram, message):
    """Answer one message sent to the bot and save the filter change. Returns the chat id, or None."""
    chat_id = str(message.get("chat", {}).get("id", ""))
    text = message.get("text") or ""
    if not chat_id or not text.startswith("/"):
        return None
    allowed = allowed_chats()
    if allowed is not None and chat_id not in allowed:
        telegram.send_message(chat_id, f"Sorry, this bot is private. Your chat id is {chat_id}.")
        return None
    try:
        changes, reply = parse_command(text)
    except ValueError as error:
        telegram.send_message(chat_id, str(error))
        return None
    filters = database.save_alert_filter(engine, chat_id, **changes)
    if text.split()[0].split("@")[0].lower() in ("/start", "/help"):
        telegram.send_message(chat_id, HELP.format(features=", ".join(FEATURE_NAMES), chat_id=chat_id))
    else:
        # The whole search after the change, so it's always clear what the bot will send.
        telegram.send_message(chat_id, ("Saved. " if changes else "") + describe_filters(filters))
    return chat_id


def read_commands(engine, telegram, wait_seconds=0):
    """Handle the messages sent to the bot since the last call. Returns the chats whose filters changed."""
    updates = telegram.get_updates(wait_seconds=wait_seconds)
    changed = []
    for update in updates:
        if "message" in update:
            chat_id = handle_message(engine, telegram, update["message"])
            if chat_id:
                changed.append(chat_id)
    if updates:
        # Confirm them, so Telegram doesn't send them again next time.
        telegram.get_updates(offset=updates[-1]["update_id"] + 1)
    return changed


# ---------- Matching apartments and sending the alerts ----------

def matches(apartment, filters):
    """Does this apartment fit this chat's search? A filter that isn't set lets everything through."""
    if filters.get("max_price") and (apartment.get("price") is None or apartment["price"] > filters["max_price"]):
        return False
    rooms = apartment.get("rooms")
    if filters.get("min_rooms") is not None and (rooms is None or float(rooms) < filters["min_rooms"]):
        return False
    if filters.get("max_rooms") is not None and (rooms is None or float(rooms) > filters["max_rooms"]):
        return False
    if filters.get("areas") and not {apartment.get("neighborhood"), apartment.get("city")} & set(filters["areas"]):
        return False
    have = {feature.strip() for feature in (apartment.get("features") or "").split(",")}
    if not set(filters.get("features") or []) <= have:
        return False
    if filters.get("no_broker") and apartment.get("broker") is not False:
        return False
    return True


def post_link(apartment):
    """A link to the post on Facebook, when we know the group and the post number."""
    group, post_id = apartment.get("group_url"), str(apartment["post_id"])
    if group and post_id.isdigit():
        return f"{group.rstrip('/')}/posts/{post_id}"
    return None


def format_alert(apartment):
    """The Telegram message for one apartment."""
    rooms = f"{float(apartment['rooms']):g} rooms" if apartment.get("rooms") is not None else "Apartment"
    lines = [f"🏠 {rooms}, {apartment['price']:,} ₪"]
    street = " ".join(str(part) for part in (apartment.get("street"), apartment.get("house_number")) if part)
    place = ", ".join(part for part in (street, apartment.get("neighborhood"), apartment.get("city")) if part)
    if place:
        lines.append(place)
    details = []
    if apartment.get("size_sqm"):
        details.append(f"{apartment['size_sqm']} m²")
    if apartment.get("floor") is not None:
        details.append(f"floor {apartment['floor']}")
    if apartment.get("features"):
        details.append(", ".join(FEATURE_NAMES.get(f.strip(), f.strip()) for f in apartment["features"].split(",")))
    if apartment.get("broker") is not None:
        details.append("broker" if apartment["broker"] else "no broker")
    if details:
        lines.append(" · ".join(details))
    if apartment.get("entry_date"):
        lines.append(f"Entry: {apartment['entry_date']}")
    if apartment.get("phone"):
        lines.append(f"Phone: {apartment['phone']}")
    link = post_link(apartment)
    lines.append(link if link else "Post text:\n" + (apartment.get("text") or "")[:500])
    return "\n".join(lines)


def send_alerts(engine, telegram, chat_ids=None):
    """Send every chat the recent apartments that match its search and weren't sent yet.

    Returns how many messages were sent. chat_ids limits it to some chats (used by --bot).
    """
    since = database.now() - timedelta(days=ALERT_WINDOW_DAYS)
    apartments = database.recent_apartments_for_alerts(engine, since)
    sent = 0
    for filters in database.load_alert_filters(engine):
        chat_id = filters["chat_id"]
        if not filters["active"] or not has_search(filters) or (chat_ids is not None and chat_id not in chat_ids):
            continue
        allowed = allowed_chats()
        if allowed is not None and chat_id not in allowed:
            continue
        already_sent = database.sent_post_ids(engine, chat_id)
        new_matches = [apartment for apartment in apartments
                       if str(apartment["post_id"]) not in already_sent and matches(apartment, filters)]
        for apartment in new_matches[-MAX_ALERTS_PER_RUN:]:  # the newest ones, if there are too many
            telegram.send_message(chat_id, format_alert(apartment))
            database.mark_alert_sent(engine, chat_id, apartment["post_id"])
            sent += 1
        waiting = len(new_matches) - MAX_ALERTS_PER_RUN
        if waiting > 0:
            # Not marked as sent: they come on the next runs, or drop out if the search gets narrower.
            telegram.send_message(chat_id, f"{waiting} more older matches are waiting and will come "
                                           f"{MAX_ALERTS_PER_RUN} at a time. Narrow your search to get fewer.")
    return sent


def run_once(engine):
    """The step main.py runs after each scrape: read new commands, then send the matches."""
    telegram = telegram_from_env()
    if telegram is None:
        print("Alerts: off (no TELEGRAM_BOT_TOKEN in .env)")
        return
    try:
        changed = read_commands(engine, telegram)
        sent = send_alerts(engine, telegram)
        print(f"Alerts: {len(changed)} filter change(s), {sent} apartment(s) sent")
    except Exception as error:  # a Telegram problem shouldn't fail the scrape, the data is already saved
        print(f"Alerts failed: {error}")


def run_bot(engine):
    """Answer the bot right away, until Ctrl+C. Handy while setting up filters or for a demo."""
    telegram = telegram_from_env()
    if telegram is None:
        print("Put TELEGRAM_BOT_TOKEN=... in .env first (create a bot with @BotFather in Telegram).")
        return
    try:
        bot = telegram.get_me()
    except RuntimeError as error:
        print(error)
        return
    print(f"Bot @{bot['username']} is running: send it /start in Telegram. Press Ctrl+C to stop.")
    try:
        while True:
            changed = read_commands(engine, telegram, wait_seconds=25)
            if changed:
                sent = send_alerts(engine, telegram, chat_ids=set(changed))
                print(f"{len(changed)} filter change(s), {sent} apartment(s) sent")
    except KeyboardInterrupt:
        print("\nBot stopped.")
