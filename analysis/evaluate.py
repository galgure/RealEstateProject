"""
Measure how well a parser reads posts, against a hand-checked answer key.

The answer key is tests/golden_posts.json: real posts (phone numbers masked) with
the correct value of every field, written by reading each post. "null" means the
post really doesn't say, and that is a correct answer too.

Each field of each post is counted as:
- correct:  the parser gave the right value (or rightly gave nothing)
- wrong:    it gave a value that isn't right, or a value the post doesn't have.
            This is the worst kind: it quietly spoils the statistics.
- missing:  the post has the value but the parser gave nothing.

Run:
    python analysis/evaluate.py                       # the regex parser only (free, no API key)
    python analysis/evaluate.py --parser ai           # the AI parser (needs ANTHROPIC_API_KEY in .env)
    python analysis/evaluate.py --parser both --save  # both side by side, saved to evaluation/results.md

The AI answers are saved in evaluation/ai_answers.json, so running it again (or on
GitHub, or on another computer) gives the same numbers without paying again.
"""

import argparse
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # the project folder
sys.path.insert(0, str(ROOT))  # so the imports below work when this file is run directly

from parsing.apartment_parser import is_seeker_post, normalize_text, parse_apartment  # noqa: E402

GOLDEN_FILE = ROOT / "tests" / "golden_posts.json"
AI_CACHE_FILE = ROOT / "evaluation" / "ai_answers.json"
RESULTS_FILE = ROOT / "evaluation" / "results.md"

# The fields that are scored, in the order they are printed.
FIELDS = ["listing_type", "price", "rooms", "size_sqm", "floor", "city", "neighborhood", "street",
          "house_number", "entry_date", "broker", "features"]
# Fields only scored when the post really is a listing (for "not a listing" posts only listing_type counts).
LISTING_FIELDS = FIELDS[1:]


def load_golden(path=GOLDEN_FILE):
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def _clean_text(value):
    if value is None:
        return None
    value = normalize_text(str(value)).strip()
    return value or None


def normalize(field, value):
    """Make two answers comparable: "3" and 3.0 rooms are the same, so are "1.11" and "1/11"."""
    if value is None or value == "" or value == []:
        return [] if field == "features" else None
    if field == "features":
        return sorted(set(value.split(", ") if isinstance(value, str) else value))
    if field == "rooms":
        return float(value)
    if field in ("price", "size_sqm", "floor", "house_number"):
        return int(value)
    if field == "entry_date":
        return _date(_clean_text(value))
    if field == "broker":
        return bool(value)
    return _clean_text(value)


def _date(text):
    """"01/12/26", "1.12.2026" and "1/12/2026" are the same date."""
    parts = text.replace(".", "/").split("/")
    if not all(part.isdigit() for part in parts):
        return text
    numbers = [int(part) for part in parts]
    if len(numbers) == 3 and numbers[2] < 100:
        numbers[2] += 2000
    return "/".join(str(number) for number in numbers)


def score_field(expected, got):
    if expected == got:
        return "correct"
    if expected not in (None, []) and got in (None, []):
        return "missing"
    return "wrong"


def regex_answer(post):
    """What the regex pipeline makes of one golden post, as a dict of fields."""
    text = post.get("text", "")
    image_text = post.get("image_text", "")
    if is_seeker_post(text):
        return {"listing_type": "not_a_listing"}
    apartment = parse_apartment(text)
    if image_text.strip():
        from parsing.data_cleaner import merge
        image_result = parse_apartment(image_text, source="image")
        apartment = merge(apartment, image_result) if text.strip() else image_result
    return apartment.to_dict()


def ai_answer_function(model=None, client=None, cache_file=AI_CACHE_FILE):
    """A function that answers one golden post with the AI parser, using and filling the cache file."""
    from parsing.ai_parser import AiExtractor

    cache = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.exists() else {}
    ai = AiExtractor(client=client, model=model, cache=cache)

    def answer(post):
        if is_seeker_post(post.get("text", "")):  # the pipeline drops these before asking the model, too
            return {"listing_type": "not_a_listing"}
        apartment = ai.extract(post.get("text", ""), post.get("image_text", ""), post_id=post.get("post_id"))
        if apartment is None:
            return {"listing_type": "not_a_listing"}
        return apartment.to_dict()

    def save_cache():
        # Write the file whenever the cache holds answers it doesn't have yet. (prefetch() hands its
        # new answers to this function already taken, so count the cache instead of new_answers.)
        on_disk = json.loads(cache_file.read_text(encoding="utf-8")) if cache_file.exists() else {}
        if len(ai.cache) > len(on_disk):
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(dict(sorted(ai.cache.items())), ensure_ascii=False, indent=1),
                                  encoding="utf-8")
        ai.take_new_answers()

    answer.prefetch = lambda posts: ai.prefetch(
        [(post.get("post_id"), post.get("text", ""), post.get("image_text", "")) for post in posts
         if not is_seeker_post(post.get("text", ""))], save=lambda _answers: save_cache())
    answer.save_cache = save_cache
    answer.extractor = ai
    return answer


def evaluate(golden, answer):
    """Score one parser on every golden post. Returns per-field counts and per-post details."""
    counts = {field: {"correct": 0, "wrong": 0, "missing": 0} for field in FIELDS}
    details = []
    for post in golden:
        expected = post["expected"]
        got = answer(post)
        is_listing = expected.get("listing_type") != "not_a_listing"
        result = {}
        for field in FIELDS if is_listing else ["listing_type"]:
            want = normalize(field, expected.get(field))
            have = normalize(field, got.get(field)) if got.get("listing_type") != "not_a_listing" or field == "listing_type" \
                else normalize(field, None)
            outcome = score_field(want, have)
            counts[field][outcome] += 1
            result[field] = (outcome, want, have)
        details.append({"post_id": post["post_id"], "fields": result})
    return counts, details


def accuracy(count):
    total = sum(count.values())
    return 100 * count["correct"] / total if total else 0.0


def overall(counts):
    total = {"correct": 0, "wrong": 0, "missing": 0}
    for count in counts.values():
        for key in total:
            total[key] += count[key]
    return total


def format_table(name, counts):
    lines = [f"{'field':<14}{'correct':>8}{'wrong':>7}{'missing':>9}{'accuracy':>10}"]
    for field in FIELDS:
        count = counts[field]
        lines.append(f"{field:<14}{count['correct']:>8}{count['wrong']:>7}{count['missing']:>9}{accuracy(count):>9.0f}%")
    total = overall(counts)
    lines.append("-" * 48)
    lines.append(f"{'overall':<14}{total['correct']:>8}{total['wrong']:>7}{total['missing']:>9}{accuracy(total):>9.0f}%")
    return f"{name}\n" + "\n".join(lines)


def format_comparison(results):
    names = list(results)
    header = f"{'field':<14}" + "".join(f"{name:>10}" for name in names)
    lines = [header]
    for field in FIELDS:
        lines.append(f"{field:<14}" + "".join(f"{accuracy(results[name][0][field]):>9.0f}%" for name in names))
    lines.append("-" * len(header))
    lines.append(f"{'overall':<14}" + "".join(f"{accuracy(overall(results[name][0])):>9.0f}%" for name in names))
    lines.append(f"{'wrong values':<14}" + "".join(f"{overall(results[name][0])['wrong']:>10}" for name in names))
    return "\n".join(lines)


def worse_posts(details_a, details_b):
    """Posts and fields where parser b got it wrong but parser a got it right."""
    found = []
    for a, b in zip(details_a, details_b):
        for field, (outcome_b, want, have_b) in b["fields"].items():
            outcome_a, _, have_a = a["fields"].get(field, ("correct", None, None))
            if outcome_a == "correct" and outcome_b != "correct":
                found.append(f"post {b['post_id']} {field}: expected {want}, got {have_b}")
    return found


def short_name(model):
    """claude-opus-5-5 -> opus-5-5, so the table columns stay narrow."""
    return model.removeprefix("claude-")


def main():
    parser = argparse.ArgumentParser(description="Score the parsers on the hand-checked posts in tests/golden_posts.json")
    parser.add_argument("--parser", choices=["regex", "ai", "both"], default="regex")
    parser.add_argument("--model", help="Claude model(s) for the AI parser, comma-separated to compare several "
                                        "(default: AI_MODEL in .env, or claude-opus-5-5)")
    parser.add_argument("--golden", default=str(GOLDEN_FILE), help="The answer key file")
    parser.add_argument("--save", action="store_true", help=f"Also write the results to {RESULTS_FILE.relative_to(ROOT)}")
    args = parser.parse_args()

    golden = load_golden(args.golden)
    listings = sum(post["expected"].get("listing_type") != "not_a_listing" for post in golden)
    print(f"{len(golden)} hand-checked posts ({listings} listings, {len(golden) - listings} not listings)\n")

    results, costs = {}, []
    if args.parser in ("regex", "both"):
        results["regex"] = evaluate(golden, regex_answer)
    if args.parser in ("ai", "both"):
        models = [model.strip() for model in (args.model or "").split(",") if model.strip()] or [None]
        for model in models:
            ai = ai_answer_function(model=model)
            ai.prefetch(golden)
            results[short_name(ai.extractor.model)] = evaluate(golden, ai)
            ai.save_cache()
            costs.append(ai.extractor.cost_summary())
            print(costs[-1] + "\n")

    report = [f"# Parser evaluation, {date.today():%Y-%m-%d}", "",
              f"{len(golden)} hand-checked posts ({listings} listings, {len(golden) - listings} not listings). "
              "Accuracy = share of fields exactly right, where \"the post doesn't say\" is also an answer. "
              "'wrong values' counts values that are there but wrong (worse than missing: they spoil the statistics).", ""]
    for name, (counts, _) in results.items():
        print(format_table(name, counts) + "\n")
        report += [f"## {name}", "", "```", format_table(name, counts), "```", ""]
    if len(results) > 1:
        comparison = format_comparison(results)
        print(comparison + "\n")
        report += ["## Side by side", "", "```", comparison, "```", ""] + [f"- {cost}" for cost in costs] + [""]
        if "regex" in results:
            for name in [name for name in results if name != "regex"]:
                mistakes = worse_posts(results["regex"][1], results[name][1])
                print(f"Fields {name} got wrong but regex got right: {len(mistakes)}")
                for line in mistakes:
                    print("  " + line)
                report += [f"## Where {name} did worse than regex ({len(mistakes)})", ""] + \
                          [f"- {line}" for line in mistakes] + [""]
    if args.save:
        RESULTS_FILE.parent.mkdir(parents=True, exist_ok=True)
        RESULTS_FILE.write_text("\n".join(report) + "\n", encoding="utf-8")
        print(f"\nSaved to {RESULTS_FILE.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
