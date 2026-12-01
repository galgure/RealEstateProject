import numpy as np
import pytest

import database
import rent_model

NEIGHBORHOODS = {"פלורנטין": 0, "הצפון הישן": 2500, "יד אליהו": -1000, "נווה צדק": 4000}


def fake_apartments(count=300, seed=0):
    """Apartments whose rent follows a known rule, plus some noise, so we know what a model should learn."""
    random = np.random.default_rng(seed)
    rows = []
    for number in range(count):
        rooms = float(random.choice([1.5, 2, 2.5, 3, 3.5, 4, 5]))
        size = int(rooms * 25 + random.integers(-10, 10))
        neighborhood = list(NEIGHBORHOODS)[number % len(NEIGHBORHOODS)]
        parking = random.random() < 0.3
        price = 1500 * rooms + 25 * size + NEIGHBORHOODS[neighborhood] + (600 if parking else 0)
        rows.append({
            "post_id": f"p{number}",
            "price": int(price + random.normal(0, 300)),
            "rooms": rooms,
            # some posts leave the size out, like real ones
            "size_sqm": None if number % 7 == 0 else size,
            "floor": int(random.integers(0, 10)),
            "neighborhood": neighborhood,
            "city": "תל אביב",
            "source": "yad2" if number % 3 == 0 else "facebook",
            "broker": [True, False, None][number % 3],
            "features": "parking, balcony" if parking else "balcony",
        })
    return rows


@pytest.fixture(scope="module")
def result():
    rows = fake_apartments()
    # One flat that is far cheaper than its details say it should be.
    rows.append({"post_id": "bargain", "price": 6000, "rooms": 4.0, "size_sqm": 100, "floor": 3,
                 "neighborhood": "נווה צדק", "city": "תל אביב", "source": "facebook",
                 "broker": False, "features": "parking"})
    return rent_model.train(rows)


def test_features_text_becomes_yes_no_columns():
    table = rent_model.apartments_table([
        {"post_id": "1", "price": 5000, "rooms": 2, "features": "parking, safe_room", "broker": True},
        {"post_id": "2", "price": 6000, "rooms": None, "features": None, "broker": None},
        {"post_id": "3", "price": None, "rooms": 3},  # no price: can't learn from it
    ])
    assert list(table["post_id"]) == ["1", "2"]
    assert list(table["has_parking"]) == [1, 0]
    assert list(table["has_safe_room"]) == [1, 0]
    assert list(table["has_balcony"]) == [0, 0]
    assert list(table["broker"]) == ["broker", "unknown"]
    assert list(table["neighborhood"]) == ["unknown", "unknown"]


def test_too_few_apartments_is_a_clear_error():
    with pytest.raises(ValueError, match="need at least"):
        rent_model.train(fake_apartments(count=20))


def test_models_beat_the_baseline(result):
    scores = {score.name: score for score in result.scores}
    baseline = scores["baseline (median rent by rooms)"]
    assert set(scores) == {"baseline (median rent by rooms)", "linear regression",
                           "decision tree", "random forest", "gradient boosting"}
    assert not result.best_name.startswith("baseline")
    assert scores[result.best_name].test_mae < baseline.test_mae * 0.8
    assert result.train_size + result.test_size == result.apartments == 301


def test_importance_finds_what_sets_the_price(result):
    top = list(result.importance["feature"].head(3))
    assert "rooms" in top or "size_sqm" in top
    # floor was random noise in the fake data, so it should matter less than neighborhood
    importance = result.importance.set_index("feature")["mae_increase"]
    assert importance["neighborhood"] > importance["floor"]


def test_the_bargain_is_the_top_good_find(result):
    top = result.predictions.iloc[0]
    assert top["post_id"] == "bargain"
    assert top["good_find"]
    assert top["good_find_score"] > 0.3
    assert len(result.predictions) == 301


def test_saved_model_predicts_new_apartments(result, tmp_path):
    path = tmp_path / "model.joblib"
    rent_model.save_model(result.model, path)
    model = rent_model.load_model(path)
    small, big = rent_model.predict_rent(model, [
        {"rooms": 2, "size_sqm": 50, "neighborhood": "פלורנטין", "city": "תל אביב"},
        # a neighborhood the model never saw still gets a prediction
        {"rooms": 5, "size_sqm": 125, "neighborhood": "שכונה חדשה", "city": "תל אביב", "features": "parking"},
    ])
    assert small < big


def test_report_mentions_best_model_and_good_finds(result):
    text = rent_model.report(result)
    assert f"Best model: **{result.best_name}**" in text
    assert "| bargain |" in text


def test_predictions_are_saved_to_the_database(result, tmp_path):
    engine = database.connect(f"sqlite:///{tmp_path / 'test.db'}")
    posts = [{"id": post_id, "text": "", "images": []} for post_id in result.predictions["post_id"]]
    database.save_raw_posts(engine, posts)
    assert database.save_rent_predictions(engine, result.predictions, result.best_name) == 301
    # a second run replaces the rows instead of adding more
    assert database.save_rent_predictions(engine, result.predictions.head(5), result.best_name) == 5
    rows = database.query_view(engine, "rent_predictions")
    assert len(rows) == 5 and rows[0]["model"] == result.best_name
