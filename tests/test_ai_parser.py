"""Tests for the AI parser. They use a fake Claude client: no API key, no network, no cost."""

import json
from types import SimpleNamespace

from db import database
from analysis import evaluate
from parsing.ai_parser import PROMPT_VERSION, AiExtractor, cache_key, mask_private_details, post_text_for_model, validate
from parsing.data_cleaner import clean_apartments_data

POST = 'להשכרה דירת 3 חדרים בפלורנטין, רחוב ויטל 5, כניסה 1.11.2026, 7,500 ש"ח. ללא תיווך. 054-1234567'

ANSWER = {"listing_type": "apartment", "price": 7500, "rooms": 3, "size_sqm": None, "floor": None,
          "city": "תל אביב", "neighborhood": "פלורנטין", "street": "ויטל", "house_number": 5,
          "entry_date": "1.11.2026", "broker": False, "features": []}


class FakeMessages:
    def __init__(self, answers, stop_reason="end_turn"):
        self.answers = list(answers)
        self.requests = []
        self.stop_reason = stop_reason

    def create(self, **request):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(
            stop_reason=self.stop_reason,
            content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=json.dumps(answer))],
            usage=SimpleNamespace(input_tokens=100, output_tokens=50, cache_read_input_tokens=2000,
                                  cache_creation_input_tokens=0),
        )


class FakeClient:
    def __init__(self, *answers, stop_reason="end_turn"):
        self.messages = FakeMessages(answers, stop_reason)
        self.beta = SimpleNamespace(messages=self.messages)


def test_phone_numbers_emails_and_links_are_masked_before_sending():
    text = mask_private_details("התקשרו 054-1234567 או 03-5551234, dana@mail.com, https://wa.me/972541234567")
    assert "1234567" not in text and "555" not in text and "dana" not in text and "wa.me" not in text
    assert "[טלפון]" in text


def test_answer_becomes_a_checked_apartment():
    client = FakeClient(ANSWER)
    apartment = AiExtractor(client=client, model="claude-opus-5-5").extract(POST)
    assert apartment.price == 7500 and apartment.rooms == 3.0
    assert apartment.neighborhood == "פלורנטין" and apartment.street == "ויטל" and apartment.house_number == 5
    assert apartment.entry_date == "1/11/2026"
    assert apartment.broker is False
    assert apartment.phone == "054-1234567"  # from the regex, the model never sees it
    assert apartment.parser == "ai"

    request = client.messages.requests[0]
    assert "054-1234567" not in request["messages"][0]["content"]
    assert request["output_config"]["format"]["type"] == "json_schema"
    assert request["system"][0]["cache_control"] == {"type": "ephemeral"}


def test_values_out_of_range_are_dropped():
    apartment = validate({**ANSWER, "price": 2026, "rooms": 40, "floor": 67, "size_sqm": 3})
    assert apartment.price == 2026  # a believable price is kept: the prompt, not the check, handles dates
    assert apartment.rooms is None and apartment.floor is None and apartment.size_sqm is None
    assert validate({**ANSWER, "price": 300}).price is None


def test_place_names_are_matched_to_the_reference_lists():
    apartment = validate({**ANSWER, "neighborhood": "צפון ישן", "city": "יפו"})
    assert apartment.neighborhood == "הצפון הישן"
    assert apartment.city == "תל אביב"


def test_not_a_listing_returns_none():
    answer = {**ANSWER, "listing_type": "not_a_listing"}
    assert AiExtractor(client=FakeClient(answer)).extract("מחפשת דירה בצפון") is None


def test_answers_are_cached_so_the_same_post_is_paid_for_once():
    client = FakeClient(ANSWER)
    ai = AiExtractor(client=client, model="claude-haiku-5-5")
    ai.extract(POST, post_id="1")
    ai.extract(POST, post_id="1")
    assert len(client.messages.requests) == 1
    [saved] = ai.take_new_answers()
    assert saved["prompt_version"] == PROMPT_VERSION and saved["model"] == "claude-haiku-5-5"
    assert saved["cache_key"] == cache_key(post_text_for_model(POST), "claude-haiku-5-5")


def test_a_new_prompt_version_or_model_asks_again():
    text = post_text_for_model(POST)
    assert cache_key(text, "claude-opus-5-5", "v1") != cache_key(text, "claude-opus-5-5", "v2")
    assert cache_key(text, "claude-opus-5-5") != cache_key(text, "claude-haiku-5-5")


def test_failed_call_falls_back_to_the_regex_parser():
    ai = AiExtractor(client=FakeClient(ConnectionError("no network")))
    apartment = ai.extract(POST)
    assert apartment.parser == "regex"
    assert apartment.price == 7500
    assert ai.failures == 1


def test_a_wrong_api_key_switches_the_run_to_regex_after_one_try(capsys):
    class AuthenticationError(Exception):
        pass

    client = FakeClient(AuthenticationError("401"))
    ai = AiExtractor(client=client)
    first = ai.extract(POST)
    second = ai.extract('דירת 2 חדרים 5000 ש"ח')
    assert first.parser == second.parser == "regex"
    assert len(client.messages.requests) == 1  # no more calls once the key was refused
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().out


def test_refusal_falls_back_to_the_regex_parser():
    apartment = AiExtractor(client=FakeClient(ANSWER, stop_reason="refusal")).extract(POST)
    assert apartment.parser == "regex"


def test_prefetch_asks_in_parallel_and_skips_cached_posts():
    other = 'דירת 2 חדרים ביפו 5000 ש"ח'
    client = FakeClient(ANSWER, {**ANSWER, "price": 5000, "rooms": 2})
    saved = []
    ai = AiExtractor(client=client)
    ai.prefetch([("1", POST, ""), ("2", other, ""), ("3", POST, "")], workers=2, save=saved.extend)
    assert len(client.messages.requests) == 2  # post 3 has the same text as post 1
    assert len(saved) == 2
    ai.extract(POST)
    assert len(client.messages.requests) == 2


def test_pipeline_with_the_ai_parser_saves_answers_and_parser_column(tmp_path):
    engine = database.connect(f"sqlite:///{tmp_path / 'test.db'}")
    posts = [{"id": "p1", "text": POST, "images": [], "image_text": ""}]
    database.save_raw_posts(engine, posts)
    ai = AiExtractor(client=FakeClient(ANSWER), model="claude-opus-5-5")
    apartments = clean_apartments_data(posts, ai=ai)
    database.save_apartments(engine, apartments)
    database.save_ai_answers(engine, ai.take_new_answers())

    [row] = database.query_view(engine, "apartments")
    assert row["parser"] == "ai" and row["price"] == 7500
    cache = database.load_ai_answers(engine, "claude-opus-5-5", PROMPT_VERSION)
    assert list(cache.values()) == [ANSWER]
    # A second run reads the answer from the database instead of calling the model.
    second = AiExtractor(client=FakeClient(), model="claude-opus-5-5", cache=cache)
    assert clean_apartments_data(posts, ai=second)[0]["price"] == 7500


def test_evaluate_counts_correct_wrong_and_missing():
    golden = [
        {"post_id": "a", "text": "", "expected": {**ANSWER, "size_sqm": 70}},
        {"post_id": "b", "text": "", "expected": {"listing_type": "not_a_listing"}},
    ]
    answers = {"a": {**ANSWER, "price": 2026, "entry_date": "1/11/2026"}, "b": {"listing_type": "apartment"}}
    counts, details = evaluate.evaluate(golden, lambda post: answers[post["post_id"]])
    assert counts["price"] == {"correct": 0, "wrong": 1, "missing": 0}
    assert counts["size_sqm"] == {"correct": 0, "wrong": 0, "missing": 1}
    assert counts["entry_date"]["correct"] == 1
    assert counts["listing_type"] == {"correct": 1, "wrong": 1, "missing": 0}
    assert set(details[1]["fields"]) == {"listing_type"}  # only listing_type counts for non-listings


def test_regex_baseline_runs_on_a_golden_post():
    answer = evaluate.regex_answer({"text": POST})
    assert answer["price"] == 7500
    assert evaluate.regex_answer({"text": "מחפשת דירה בפלורנטין"}) == {"listing_type": "not_a_listing"}


def test_golden_set_is_complete_and_has_no_phone_numbers():
    from parsing.ai_parser import PHONE
    golden = evaluate.load_golden()
    assert len(golden) == 100
    assert len({post["post_id"] for post in golden}) == 100
    for post in golden:
        assert set(post["expected"]) <= set(evaluate.FIELDS)
        assert not PHONE.search(post["text"] + post["image_text"]), post["post_id"]


def test_evaluate_saves_ai_answers_so_a_rerun_is_free(tmp_path):
    cache_file = tmp_path / "ai_answers.json"
    golden = [{"post_id": "a", "text": POST, "image_text": "", "expected": ANSWER}]
    answer = evaluate.ai_answer_function(client=FakeClient(ANSWER), cache_file=cache_file)
    answer.prefetch(golden)
    evaluate.evaluate(golden, answer)
    answer.save_cache()
    assert len(json.loads(cache_file.read_text(encoding="utf-8"))) == 1

    again = evaluate.ai_answer_function(client=FakeClient(), cache_file=cache_file)  # no answers: any call would fail
    counts, _ = evaluate.evaluate(golden, again)
    assert counts["price"]["correct"] == 1
