"""
Extract apartment details from a rental post with an AI model (Claude), instead of regex rules.

The regex parser in apartment_parser.py is the baseline. This module does the same
job with a large language model and returns the same `Apartment` object, so the
rest of the pipeline (database, SQL views, dashboard, alerts) doesn't change.

How it works, in four parts:
1. Instructions (SYSTEM_PROMPT): the task and the rules learned from the regex
   parser's mistakes (notes/parser-problems-for-the-model.md), plus a few solved
   example posts. None of the examples come from the test set.
2. Structured output (OUTPUT_SCHEMA): the API makes the model answer in exactly
   this JSON shape, so there is no "the model wrote broken JSON" bug.
3. Checks after the answer (validate): the model is never trusted blindly.
   Values outside sensible ranges are dropped, place names are matched to the
   reference lists, and the phone number always comes from the regex parser.
4. A cache (AiExtractor.cache): every answer is saved with the prompt version and
   the model that produced it, so re-running costs nothing until the
   instructions change. If the API call fails, the post falls back to regex.

Privacy: phone numbers, e-mails and links are masked before the text is sent.

Needs ANTHROPIC_API_KEY in .env (never on GitHub). The tests use a fake client.
"""

import hashlib
import json
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor

from apartment_parser import (
    FEATURE_KEYWORDS, MAX_RENT, MAX_ROOMS, MIN_RENT, TEL_AVIV_NEIGHBORHOODS, TEL_AVIV_STREETS,
    Apartment, normalize_text, parse_apartment, extract_phone,
)

# Change this every time SYSTEM_PROMPT or OUTPUT_SCHEMA changes, so cached answers
# from the old instructions are not reused, and every saved row says which version made it.
PROMPT_VERSION = "v1"
DEFAULT_MODEL = "claude-opus-5-5"
# Models that can hand a refused request to another model on the server ("fallbacks").
MODELS_WITH_FALLBACKS = ("claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1")
FALLBACK_BETA = "server-side-fallback-2026-07-01"

LISTING_TYPES = ["apartment", "room", "sublet", "not_a_listing"]
FEATURES = list(FEATURE_KEYWORDS)


def _nullable(kind, **extra):
    return {"anyOf": [{"type": kind, **extra}, {"type": "null"}]}


OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "listing_type": {"type": "string", "enum": LISTING_TYPES},
        "price": _nullable("integer"),
        "rooms": _nullable("number"),
        "size_sqm": _nullable("integer"),
        "floor": _nullable("integer"),
        "city": _nullable("string"),
        "neighborhood": _nullable("string"),
        "street": _nullable("string"),
        "house_number": _nullable("integer"),
        "entry_date": _nullable("string"),
        "broker": _nullable("boolean"),
        "features": {"type": "array", "items": {"type": "string", "enum": FEATURES}},
    },
    "required": ["listing_type", "price", "rooms", "size_sqm", "floor", "city", "neighborhood", "street",
                 "house_number", "entry_date", "broker", "features"],
    "additionalProperties": False,
}

NEIGHBORHOOD_NAMES = sorted({name for _, name in TEL_AVIV_NEIGHBORHOODS})

# The rules below are the regex parser's known mistakes, written as instructions.
SYSTEM_PROMPT = f"""You read Hebrew posts from Israeli apartment-for-rent groups (mostly Tel Aviv) and fill in a fixed set of fields.

Answer only with the JSON the schema asks for. Use null whenever the post does not say. "Not said" is a correct answer: never guess a value that isn't in the post.

Fields:
- listing_type: "apartment" for a whole apartment for rent (long term). "room" for one or more rooms in a shared flat (דירת שותפים, מחפשים שותף/ה, מתפנה חדר). "sublet" for a short-term rental (סאבלט). "not_a_listing" for anything else: people looking for a flat (מחפש/ת דירה), items for sale, apartments for sale, questions, ads for services.
- price: the monthly rent of the whole unit being offered, in shekels, as an integer.
  * A date is never a price. In "כניסה 1.11.2026" the 2026 is a year.
  * If the post gives a price per roommate (3000 לשותף), the whole rent is NOT said unless the post also gives it. For listing_type "room", price is the rent of the room.
  * Prices like "7.5 אלף" or "7,500" are 7500. Ignore phone numbers, sizes, deposits (פיקדון), arnona, va'ad bayit and broker fees.
  * If there are several apartments with different prices in one post, use the first one.
- rooms: number of rooms (half rooms allowed: 2.5). "שני חדרים" is 2, "חדר וחצי" is 1.5, a studio (סטודיו) or יחידת דיור with no room count is 1. A time like "עד 20" is not a room count.
- size_sqm: the size of the apartment itself in square meters. Not the balcony, garden, roof or storage room size, and not a distance ("50 מטר מהים").
- floor: the floor number. "קרקע" is 0. Negative for basements. If the post only says "קומה אחרונה" or "גבוהה", null.
- city: the city, in Hebrew, written in full ("תל אביב", not ת"א). Jaffa (יפו) counts as "תל אביב". If the post doesn't name a city but names a Tel Aviv neighborhood or a well-known Tel Aviv street together with a Tel Aviv context, use "תל אביב". A street named after a city ("רחוב ירושלים", "שדרות ירושלים") is not the city.
- neighborhood: the neighborhood of the apartment. Prefer these names when one fits: {", ".join(NEIGHBORHOOD_NAMES)}. Otherwise write the name as it appears in the post, without extra words. Don't infer a neighborhood from the street.
- street: the street of the apartment only, without the word רחוב and without prefixes like ב/ל ("בדיזנגוף" is "דיזנגוף"). Ignore streets mentioned as nearby ("קרוב לאבן גבירול", "דקה מרוטשילד").
- house_number: the building number on that street, if given.
- entry_date: when the tenant can move in. "immediate" for כניסה מיידית / מיד. Otherwise the date as day/month or day/month/year with slashes, as written (1.11 is "1/11"). A month name alone ("כניסה בנובמבר") is "11". null if not said.
- broker: true if the post is by a real-estate agent or agency (תיווך, מתווך, דמי תיווך, an agency or a "בבלעדיות" signature, RE/MAX and similar). false if it says no broker (ללא תיווך, בלי תיווך, ישירות מבעל הדירה, מבעלים). null if it doesn't say.
- features: only things the apartment has: parking (חניה), balcony (מרפסת), safe_room (ממ"ד), elevator (מעלית), furnished (מרוהטת), air_conditioning (מזגן), pets_allowed (בעלי חיים מותרים). Not things it lacks ("ללא מעלית").

Examples:

Post: "להשכרה בפלורנטין! 2.5 חד' ברחוב ויטל, קומה 2 בלי מעלית, 55 מ\\"ר + מרפסת 8 מ\\"ר. 6,200 ש\\"ח. כניסה 1.12.2026. ללא תיווך"
Answer: {{"listing_type": "apartment", "price": 6200, "rooms": 2.5, "size_sqm": 55, "floor": 2, "city": "תל אביב", "neighborhood": "פלורנטין", "street": "ויטל", "house_number": null, "entry_date": "1/12/2026", "broker": false, "features": ["balcony"]}}

Post: "מתפנה חדר בדירת 4 חדרים ברמת גן, ליד הבורסה. 2800 לשותף כולל ארנונה. כניסה מיידית"
Answer: {{"listing_type": "room", "price": 2800, "rooms": null, "size_sqm": null, "floor": null, "city": "רמת גן", "neighborhood": null, "street": null, "house_number": null, "entry_date": "immediate", "broker": null, "features": []}}

Post: "זוג צעיר מחפש דירת 3 חדרים בצפון הישן עד 8000"
Answer: {{"listing_type": "not_a_listing", "price": null, "rooms": null, "size_sqm": null, "floor": null, "city": "תל אביב", "neighborhood": "הצפון הישן", "street": null, "house_number": null, "entry_date": null, "broker": null, "features": []}}

Post: "בבלעדיות! דירת גן מהממת 4 חדרים בבבלי, רח' ש\\"י עגנון 12, 95 מ\\"ר, חניה וממ\\"ד, 11.5 אלף. נועה - נכסים"
Answer: {{"listing_type": "apartment", "price": 11500, "rooms": 4, "size_sqm": 95, "floor": 0, "city": "תל אביב", "neighborhood": "בבלי", "street": "ש\\"י עגנון", "house_number": 12, "entry_date": null, "broker": true, "features": ["parking", "safe_room"]}}
"""

# Israeli phone numbers (mobile and landline, with or without +972), e-mails and links.
PHONE = re.compile(r"(?:\+972[\s-]?|\b0)(?:[23489]|5\d|7\d)[\s-]?\d{3}[\s-]?\d{4}\b")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
LINK = re.compile(r"https?://\S+|www\.\S+")


def mask_private_details(text):
    """Hide phone numbers, e-mails and links before the text leaves the computer."""
    text = PHONE.sub("[טלפון]", text)
    text = EMAIL.sub("[מייל]", text)
    return LINK.sub("[קישור]", text)


def post_text_for_model(text, image_text=""):
    """The text the model reads: the post, plus the text read from its images (if any)."""
    text = normalize_text(text or "").strip()
    image_text = normalize_text(image_text or "").strip()
    if image_text:
        text = f"{text}\n\n[טקסט מתוך התמונות של הפוסט]\n{image_text}".strip()
    return mask_private_details(text)


def cache_key(text, model, prompt_version=PROMPT_VERSION):
    """Same text + same model + same instructions = same answer, so it is read from the cache."""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    return f"{prompt_version}|{model}|{digest}"


def _known_name(name, places):
    if not name:
        return None
    clean = name.strip()
    for variant, known in places:
        if variant == clean:
            return known
    return clean


def _in_range(value, low, high):
    return value if value is not None and low <= value <= high else None


def validate(answer):
    """Turn the model's JSON into a checked Apartment. Values that can't be right are dropped."""
    rooms = answer.get("rooms")
    if rooms is not None:
        rooms = round(float(rooms) * 2) / 2  # rooms come in halves: 2.5, 3
    city = (answer.get("city") or "").strip() or None
    if city in ("יפו", "תל אביב יפו", "תל אביב-יפו", "תל-אביב"):
        city = "תל אביב"
    entry_date = answer.get("entry_date")
    if entry_date:
        entry_date = entry_date.strip().replace(".", "/")
    return Apartment(
        price=_in_range(answer.get("price"), MIN_RENT, MAX_RENT),
        rooms=_in_range(rooms, 1, MAX_ROOMS),
        size_sqm=_in_range(answer.get("size_sqm"), 10, 500),
        floor=_in_range(answer.get("floor"), -2, 60),
        city=city,
        neighborhood=_known_name(answer.get("neighborhood"), TEL_AVIV_NEIGHBORHOODS),
        street=_known_name(answer.get("street"), TEL_AVIV_STREETS),
        house_number=_in_range(answer.get("house_number"), 1, 999),
        entry_date=entry_date or None,
        broker=answer.get("broker"),
        # Same order as the regex parser, no repeats, only known feature names.
        features=[feature for feature in FEATURES if feature in set(answer.get("features") or [])],
        listing_type=answer.get("listing_type") if answer.get("listing_type") in LISTING_TYPES else "apartment",
    )


class AiExtractor:
    """Calls the model for one post at a time and remembers every answer.

    cache: any dict-like object, key -> raw JSON answer. main.py fills it from the
    ai_extractions table; evaluate.py from a local file. New answers are added to
    it and also listed in `new_answers`, so the caller can save them.
    """

    def __init__(self, client=None, model=None, cache=None, effort="low"):
        self.model = model or os.environ.get("AI_MODEL", "").strip() or DEFAULT_MODEL
        self.client = client
        self.cache = cache if cache is not None else {}
        self.effort = effort
        self.new_answers = []  # answers made during this run, ready for database.save_ai_answers()
        self.calls = 0
        self.failures = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self._lock = threading.Lock()

    def _client(self):
        if self.client is None:
            try:
                from dotenv import load_dotenv
                load_dotenv()
            except ImportError:
                pass
            import anthropic  # imported here so the regex-only pipeline doesn't need it
            self.client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the environment
        return self.client

    def ask_model(self, text):
        """One API call. Returns the answer as a dict, or raises if it can't be used."""
        request = dict(
            model=self.model,
            max_tokens=4000,
            # The instructions are the same for every post, so they are cached by the API
            # and each later call pays about a tenth for them.
            system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": f"Post:\n{text}"}],
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA}},
        )
        client = self._client()
        if self.model in MODELS_WITH_FALLBACKS:
            # If the model's safety check declines a post, another model answers it in the same call.
            response = client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **request)
        else:
            response = client.messages.create(**request)
        usage = getattr(response, "usage", None)
        with self._lock:
            self.calls += 1
            self.input_tokens += sum(getattr(usage, name, 0) or 0 for name in (
                "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
            self.output_tokens += getattr(usage, "output_tokens", 0) or 0
        if response.stop_reason in ("refusal", "max_tokens"):
            raise ValueError(f"model stopped with {response.stop_reason}")
        answer_text = next(block.text for block in response.content if block.type == "text")
        return json.loads(answer_text)

    def extract(self, text, image_text="", post_id=None):
        """The model's checked answer for one post, as an Apartment, or None if it isn't a listing.

        Falls back to the regex parser if the API call fails.
        """
        model_text = post_text_for_model(text, image_text)
        key = cache_key(model_text, self.model)
        answer = self.cache.get(key)
        if answer is None:
            try:
                answer = self.ask_model(model_text)
            except Exception as error:  # no key, no network, rate limit after retries, refusal...
                self.failures += 1
                print(f"AI extraction failed ({type(error).__name__}: {error}), using the regex parser for this post")
                apartment = parse_apartment(f"{text}\n{image_text}".strip())
                apartment.parser = "regex"
                return apartment
            self.cache[key] = answer
            self.new_answers.append({"cache_key": key, "post_id": post_id, "prompt_version": PROMPT_VERSION,
                                     "model": self.model, "response": answer})
        if isinstance(answer, str):
            answer = json.loads(answer)
        if answer.get("listing_type") == "not_a_listing":
            return None
        apartment = validate(answer)
        apartment.phone = extract_phone(normalize_text(f"{text}\n{image_text}"))  # regex is reliable for phones
        apartment.source = "text+image" if (image_text or "").strip() and (text or "").strip() else (
            "image" if (image_text or "").strip() else "text")
        apartment.parser = "ai"
        return apartment

    def cost_summary(self):
        return (f"AI parser ({self.model}, prompt {PROMPT_VERSION}): {self.calls} paid calls, {self.failures} failed, "
                f"{self.input_tokens:,} input and {self.output_tokens:,} output tokens")

    def prefetch(self, posts, workers=8, save=None, save_every=25):
        """Ask the model about many posts at once (several calls in parallel), filling the cache.

        posts: (post_id, text, image_text) tuples. Posts already in the cache are skipped.
        save: called with each group of new answers, so a stopped run keeps what it paid for.
        Posts that fail are left out here; extract() falls back to regex for them later.
        """
        todo, seen = [], set()
        for post_id, text, image_text in posts:
            model_text = post_text_for_model(text, image_text)
            key = cache_key(model_text, self.model)
            if key not in self.cache and key not in seen:
                seen.add(key)
                todo.append((post_id, key, model_text))
        print(f"AI parser: {len(posts) - len(todo)} posts already answered in the cache, {len(todo)} to ask {self.model}")
        if not todo:
            return 0

        def ask(item):
            post_id, key, model_text = item
            try:
                return post_id, key, self.ask_model(model_text)
            except Exception as error:
                with self._lock:
                    self.failures += 1
                print(f"  post {post_id}: AI call failed ({type(error).__name__}: {error})")
                return post_id, key, None

        done = 0
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for post_id, key, answer in pool.map(ask, todo):
                done += 1
                if answer is not None:
                    self.cache[key] = answer
                    self.new_answers.append({"cache_key": key, "post_id": post_id, "prompt_version": PROMPT_VERSION,
                                             "model": self.model, "response": answer})
                if save and len(self.new_answers) >= save_every:
                    save(self.take_new_answers())
                if done % 50 == 0:
                    print(f"  {done} of {len(todo)} done")
        if save:
            save(self.take_new_answers())
        return len(todo)

    def take_new_answers(self):
        """The answers made since the last call, to save them (then the list starts empty again)."""
        answers, self.new_answers = self.new_answers, []
        return answers
