"""
Reports printed in the terminal: data quality (python main.py --quality)
and rent statistics (python main.py --stats). Both read the SQL views in db/sql/views/.
"""

from db import database


def print_quality_report(engine):
    """Print what the quality views in db/sql/views/ found."""
    counts = database.count_rows(engine)
    print(f"\nDuplicates: {counts['apartments']} apartments, {counts['apartments_unique']} unique "
          f"({counts['apartments'] - counts['apartments_unique']} were posted more than once)")

    [coverage] = database.query_view(engine, "quality_field_coverage")
    print("\nHow often each field was found:")
    for column, value in coverage.items():
        if column.endswith("_pct"):
            print(f"  {column[:-4]:<13}{value or 0:>6}%")

    issues = database.query_view(engine, "quality_issues")
    print(f"\nValues that look wrong: {len(issues)}")
    for issue in issues:
        print(f"  post {issue['post_id']}: {issue['issue']} ({issue['value']})")

    print("\nBy day (posts first seen, apartments found, % with a price):")
    for day in sorted(database.query_view(engine, "quality_by_day"), key=lambda row: str(row["day"])):
        print(f"  {day['day']}  {day['posts']:>4}  {day['apartments']:>4}  {day['price_found_pct'] or 0:>5}%")


def _shekels(value):
    return f"{int(value):,} ₪" if value is not None else "-"


def print_rent_statistics(engine):
    """Print the rent statistics views (db/sql/views/rent_*.sql). Prices are medians."""
    base = database.query_view(engine, "rent_base")
    print(f"\nBased on {len(base)} whole apartments with a price "
          "(each counted once, rooms in shared flats, sublets and odd values left out).")

    print("\nBy rooms (apartments, typical rent, average rent per m²):")
    for row in sorted(database.query_view(engine, "rent_by_rooms"), key=lambda row: float(row["rooms"])):
        print(f"  {float(row['rooms']):>4g} rooms  {row['listings']:>4}  {_shekels(row['median_price']):>9}"
              f"  {_shekels(row['avg_price_per_sqm']):>7}")

    print("\nBy neighborhood, most apartments first (apartments, typical rent, average rooms, rent per m²):")
    neighborhoods = sorted(database.query_view(engine, "rent_by_neighborhood"), key=lambda row: -row["listings"])
    for row in neighborhoods:
        place = f"{row['neighborhood']}, {row['city'] or '?'}"
        print(f"  {place:<28}{row['listings']:>4}  {_shekels(row['median_price']):>9}"
              f"  {float(row['avg_rooms'] or 0):>4}  {_shekels(row['avg_price_per_sqm']):>7}")

    print("\nBroker or not, by rooms (apartments, typical rent):")
    for row in sorted(database.query_view(engine, "rent_by_broker"), key=lambda row: (float(row["rooms"]), row["broker"])):
        print(f"  {float(row['rooms']):>4g} rooms  {row['broker']:<10}{row['listings']:>4}  {_shekels(row['median_price']):>9}")

    print("\nBy day first posted (apartments, typical rent):")
    for row in sorted(database.query_view(engine, "rent_by_day"), key=lambda row: str(row["day"])):
        print(f"  {row['day']}  {row['listings']:>4}  {_shekels(row['median_price']):>9}")
