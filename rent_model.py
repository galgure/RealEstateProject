"""
Rent prediction model: guess an apartment's monthly rent from its details,
and use that guess to spot "good finds" (listings much cheaper than expected).

Run it with:
    python main.py --train-model

What it does, step by step:
  1. Reads the clean apartments from the rent_base view (each apartment once,
     whole apartments only, no flagged values; see sql/views/rent_base.sql).
  2. Turns each apartment into numbers a model can learn from ("features"):
     rooms, size, floor, neighborhood, city, source, broker, and yes/no columns
     for parking, balcony, safe room, elevator, furniture, air conditioning, pets.
  3. Keeps 20% of the apartments aside as a test set the models never see while
     they learn, so the final score shows how well they do on NEW apartments.
  4. Trains a simple baseline and four real models on the other 80%:
       - baseline: the median rent for that number of rooms (what --stats already shows)
       - linear regression: a straight-line formula
       - decision tree: a chain of yes/no questions ("more than 3 rooms?")
       - random forest: hundreds of trees, each on a random part of the data, averaged
       - gradient boosting: trees built one after another, each fixing the last one's mistakes
     Each tree model tries a few settings (how deep a tree may grow, ...) with
     5-fold cross-validation on the training set, and keeps the best ones.
  5. Picks the model with the lowest cross-validation error (not the test error:
     choosing by the test set would make the test score look better than it is),
     then reports every model's error on the test set.
  6. Measures which features matter most (permutation importance: shuffle one
     column and see how much worse the predictions get).
  7. Predicts every apartment's rent with a model that did NOT see that apartment
     (cross_val_predict), and saves "good find" scores to the rent_predictions table.
  8. Saves the final model (trained on all apartments) to models/rent_model.joblib.

The error measure is MAE (mean absolute error): on average, how many shekels
the guess is off by. Lower is better.
"""

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, RegressorMixin, clone
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import GridSearchCV, KFold, cross_val_predict, cross_val_score, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from sklearn.tree import DecisionTreeRegressor

from apartment_parser import FEATURE_KEYWORDS

NUMBER_COLUMNS = ["rooms", "size_sqm", "floor"]
CATEGORY_COLUMNS = ["neighborhood", "city", "source", "broker"]
FLAG_COLUMNS = [f"has_{feature}" for feature in FEATURE_KEYWORDS]  # has_parking, has_balcony, ...
FEATURE_COLUMNS = NUMBER_COLUMNS + CATEGORY_COLUMNS + FLAG_COLUMNS

TEST_SHARE = 0.2          # 20% of the apartments are kept aside for the final test
FOLDS = 5                 # cross-validation splits the training set 5 ways
RANDOM_STATE = 42         # fixed, so every run splits the data the same way and results can be compared
MIN_APARTMENTS = 50       # fewer than this and the scores mean very little
MIN_CATEGORY_COUNT = 5    # a neighborhood with fewer listings is grouped as "other"
GOOD_FIND_SHARE = 0.15    # 15% or more below the predicted rent is a good find

MODEL_FILE = Path("models/rent_model.joblib")
REPORT_FILE = Path("output/model_report.md")


class MedianRentByRooms(BaseEstimator, RegressorMixin):
    """Baseline: guess the median rent of the training apartments with the same number of rooms.

    A real model is only worth it if it beats this simple rule clearly.
    """

    def fit(self, X, y):
        prices = pd.Series(np.asarray(y, dtype=float), index=X.index)
        self.overall_median_ = float(prices.median())
        self.median_by_rooms_ = prices.groupby(X["rooms"]).median().to_dict()
        return self

    def predict(self, X):
        return np.array([self.median_by_rooms_.get(rooms, self.overall_median_) for rooms in X["rooms"]])


def apartments_table(rows):
    """The model's input table: one row per apartment, the price, and the feature columns.

    `rows` are apartments as dicts (from the rent_base view) or a DataFrame.
    Missing numbers stay empty (NaN): the model fills them in, and also gets a
    yes/no column saying the value was missing, since that itself can tell
    something (a post without a size is often a smaller flat).
    """
    table = pd.DataFrame(rows).copy()
    for column in ["post_id", "price", "features", *NUMBER_COLUMNS, *CATEGORY_COLUMNS]:
        if column not in table:
            table[column] = None
    table = table.dropna(subset=["price"]).reset_index(drop=True)

    table["price"] = table["price"].astype(float)
    for column in NUMBER_COLUMNS:
        table[column] = pd.to_numeric(table[column], errors="coerce")
    table["neighborhood"] = table["neighborhood"].fillna("unknown")
    table["city"] = table["city"].fillna("unknown")
    table["source"] = table["source"].fillna("facebook")
    table["broker"] = table["broker"].map({True: "broker", False: "no broker", 1: "broker", 0: "no broker"})
    table["broker"] = table["broker"].fillna("unknown")

    # features is text like "parking, balcony"; split it into one 0/1 column each.
    features = table["features"].fillna("").map(lambda text: {f.strip() for f in str(text).split(",")})
    for feature in FEATURE_KEYWORDS:
        table[f"has_{feature}"] = features.map(lambda found, feature=feature: int(feature in found))
    return table


def preprocessing():
    """Turns the feature columns into numbers every model can use."""
    return ColumnTransformer([
        # Empty rooms/size/floor become the median, plus a "was missing" 0/1 column.
        ("numbers", SimpleImputer(strategy="median", add_indicator=True), NUMBER_COLUMNS),
        # One 0/1 column per neighborhood (city, source, broker); rare ones are grouped together,
        # and a neighborhood the model never saw counts as one of the rare ones.
        ("categories", OneHotEncoder(handle_unknown="infrequent_if_exist", min_frequency=MIN_CATEGORY_COUNT,
                                     sparse_output=False), CATEGORY_COLUMNS),
        ("flags", "passthrough", FLAG_COLUMNS),
    ])


def candidate_models():
    """name -> (model, settings to try). The settings are tried with cross-validation."""
    def pipeline(model):
        return Pipeline([("prepare", preprocessing()), ("model", model)])

    return {
        "baseline (median rent by rooms)": (MedianRentByRooms(), {}),
        "linear regression": (pipeline(LinearRegression()), {}),
        "decision tree": (pipeline(DecisionTreeRegressor(random_state=RANDOM_STATE)), {
            "model__max_depth": [3, 5, 8, None],
            "model__min_samples_leaf": [1, 5, 10],
        }),
        "random forest": (pipeline(RandomForestRegressor(n_estimators=200, random_state=RANDOM_STATE, n_jobs=-1)), {
            "model__min_samples_leaf": [1, 3, 5],
            "model__max_features": [1.0, 0.5],
        }),
        "gradient boosting": (pipeline(GradientBoostingRegressor(random_state=RANDOM_STATE)), {
            "model__n_estimators": [100, 300],
            "model__learning_rate": [0.05, 0.1],
            "model__max_depth": [2, 3],
        }),
    }


@dataclass
class ModelScore:
    name: str
    cv_mae: float        # average error in cross-validation on the training set (used to choose)
    test_mae: float      # average error on the test set (the honest final score)
    test_r2: float       # share of the differences in rent the model explains (1.0 = perfect)
    test_median_percent_error: float
    settings: dict = field(default_factory=dict)


@dataclass
class TrainingResult:
    apartments: int
    train_size: int
    test_size: int
    scores: list          # ModelScore, best first
    best_name: str
    importance: pd.DataFrame   # feature, mae_increase
    predictions: pd.DataFrame  # post_id, price, predicted_price, good_find_score, ...
    model: object = None       # the best model, trained on all apartments


def _search(model, settings, X, y, folds):
    """Try the settings with cross-validation and return the best model, its settings and CV error."""
    if settings:
        search = GridSearchCV(model, settings, cv=folds, scoring="neg_mean_absolute_error", n_jobs=-1)
        search.fit(X, y)
        return search.best_estimator_, search.best_params_, -search.best_score_
    cv_mae = -cross_val_score(model, X, y, cv=folds, scoring="neg_mean_absolute_error").mean()
    return clone(model).fit(X, y), {}, cv_mae


def train(rows, models=None):
    """Train and compare all models on these apartments. See the top of this file."""
    table = apartments_table(rows)
    if len(table) < MIN_APARTMENTS:
        raise ValueError(f"Only {len(table)} apartments with a price; need at least {MIN_APARTMENTS} to train a model.")
    X, y = table[FEATURE_COLUMNS], table["price"]
    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=TEST_SHARE, random_state=RANDOM_STATE)
    folds = KFold(n_splits=FOLDS, shuffle=True, random_state=RANDOM_STATE)

    scores, fitted = [], {}
    for name, (model, settings) in (models or candidate_models()).items():
        print(f"  training {name}...")
        best, best_settings, cv_mae = _search(model, settings, X_train, y_train, folds)
        guess = best.predict(X_test)
        scores.append(ModelScore(
            name=name,
            cv_mae=cv_mae,
            test_mae=mean_absolute_error(y_test, guess),
            test_r2=r2_score(y_test, guess),
            test_median_percent_error=float(np.median(np.abs(guess - y_test) / y_test) * 100),
            settings={key.removeprefix("model__"): value for key, value in best_settings.items()},
        ))
        fitted[name] = best
    scores.sort(key=lambda score: score.cv_mae)
    best_name = scores[0].name
    best_model = fitted[best_name]

    # Shuffle one column at a time in the test set and see how much the error grows.
    shuffled = permutation_importance(best_model, X_test, y_test, scoring="neg_mean_absolute_error",
                                      n_repeats=10, random_state=RANDOM_STATE)
    importance = pd.DataFrame({"feature": FEATURE_COLUMNS, "mae_increase": shuffled.importances_mean})
    importance = importance.sort_values("mae_increase", ascending=False).reset_index(drop=True)

    # A good-find score for every apartment, each predicted by a model trained
    # without it (otherwise the model would already "know" its price).
    predicted = cross_val_predict(clone(best_model), X, y, cv=folds)
    predictions = table[["post_id", "price", "rooms", "size_sqm", "neighborhood", "city", "source"]].copy()
    predictions["predicted_price"] = predicted.round()
    predictions["good_find_score"] = ((predicted - table["price"]) / predicted).round(3)
    predictions["good_find"] = predictions["good_find_score"] >= GOOD_FIND_SHARE
    predictions = predictions.sort_values("good_find_score", ascending=False).reset_index(drop=True)

    final_model = clone(best_model).fit(X, y)  # all apartments, for predicting new ones later
    return TrainingResult(
        apartments=len(table), train_size=len(X_train), test_size=len(X_test), scores=scores,
        best_name=best_name, importance=importance, predictions=predictions, model=final_model,
    )


def predict_rent(model, apartments):
    """Predicted rent for new apartments (dicts like the apartments table rows)."""
    table = apartments_table([{**apartment, "price": apartment.get("price") or 0} for apartment in apartments])
    return model.predict(table[FEATURE_COLUMNS])


def save_model(model, path=MODEL_FILE):
    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, path)


def load_model(path=MODEL_FILE):
    return joblib.load(path)


def _shekels(value):
    return f"{round(value):,} ₪"


def report(result, good_finds=10):
    """The results as Markdown text (printed, and saved to output/model_report.md)."""
    baseline = next(score for score in result.scores if score.name.startswith("baseline"))
    best = result.scores[0]
    lines = [
        f"# Rent prediction model, {datetime.now():%Y-%m-%d}",
        "",
        f"{result.apartments} apartments: {result.train_size} to train on, {result.test_size} kept aside to test.",
        "",
        "## Models (best first, chosen by cross-validation error)",
        "",
        "| Model | CV error (MAE) | Test error (MAE) | Test R² | Typical % off | Best settings |",
        "|---|---|---|---|---|---|",
    ]
    for score in result.scores:
        settings = ", ".join(f"{key}={value}" for key, value in score.settings.items()) or "-"
        lines.append(f"| {score.name} | {_shekels(score.cv_mae)} | {_shekels(score.test_mae)} | "
                     f"{score.test_r2:.2f} | {score.test_median_percent_error:.0f}% | {settings} |")
    improvement = (baseline.test_mae - best.test_mae) / baseline.test_mae * 100
    lines += [
        "",
        f"Best model: **{best.name}**. On apartments it never saw it is off by {_shekels(best.test_mae)} "
        f"on average, versus {_shekels(baseline.test_mae)} for the median-by-rooms baseline "
        f"({improvement:.0f}% {'better' if improvement >= 0 else 'worse'}).",
        "",
        "## What matters most (permutation importance)",
        "",
        "How much the test error grows when one column is shuffled. Bigger = the model relies on it more.",
        "",
        "| Feature | Error grows by |",
        "|---|---|",
    ]
    lines += [f"| {row.feature} | {_shekels(row.mae_increase)} |" for row in result.importance.itertuples()]
    finds = result.predictions[result.predictions["good_find"]]
    lines += [
        "",
        f"## Good finds: {len(finds)} apartments at least {GOOD_FIND_SHARE:.0%} below their predicted rent",
        "",
        "Worth a second look, but a big gap can also mean a wrong price or a detail the post left out.",
        "",
        "| post_id | Source | Where | Rooms | m² | Price | Predicted | Cheaper by |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in finds.head(good_finds).itertuples():
        size = "-" if pd.isna(row.size_sqm) else f"{row.size_sqm:.0f}"
        rooms = "-" if pd.isna(row.rooms) else f"{row.rooms:g}"
        lines.append(f"| {row.post_id} | {row.source} | {row.neighborhood}, {row.city} | {rooms} | {size} | "
                     f"{_shekels(row.price)} | {_shekels(row.predicted_price)} | {row.good_find_score:.0%} |")
    return "\n".join(lines) + "\n"


def run(engine):
    """python main.py --train-model: train on the database, report, and save the results."""
    import database  # here, so the model code can be used and tested without a database

    rows = database.query_view(engine, "rent_base")
    print(f"Training rent models on {len(rows)} apartments from rent_base")
    result = train(rows)
    text = report(result)
    print("\n" + text)

    REPORT_FILE.parent.mkdir(parents=True, exist_ok=True)
    REPORT_FILE.write_text(text, encoding="utf-8")
    save_model(result.model)
    saved = database.save_rent_predictions(engine, result.predictions, result.best_name)
    print(f"Saved the report to {REPORT_FILE}, the model to {MODEL_FILE}, "
          f"and {saved} predictions to the rent_predictions table.")
    return result
