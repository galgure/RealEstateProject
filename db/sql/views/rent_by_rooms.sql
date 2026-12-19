-- Typical rent for each number of rooms.
--
-- "Typical" is the median: the middle price, with half the apartments cheaper and
-- half more expensive. Unlike the average, a few luxury flats don't pull it up.
-- PostgreSQL has PERCENTILE_CONT for this but SQLite doesn't, so it's done by hand
-- (the same way in every rent_by_* view): number the prices from cheapest, then take
-- the middle one, or the average of the two middle ones when the count is even.
-- Groups with fewer than 3 apartments are left out, a median of 1 or 2 says little.
WITH ranked AS (
    SELECT
        rooms,
        price,
        ROW_NUMBER() OVER (PARTITION BY rooms ORDER BY price) AS position,
        COUNT(*) OVER (PARTITION BY rooms) AS listings,
        AVG(price_per_sqm) OVER (PARTITION BY rooms) AS avg_price_per_sqm
    FROM rent_base
    WHERE rooms IS NOT NULL
)
SELECT
    rooms,
    listings,
    ROUND(AVG(price)) AS median_price,
    ROUND(avg_price_per_sqm) AS avg_price_per_sqm
FROM ranked
WHERE listings >= 3
  AND position IN ((listings + 1) / 2, (listings + 2) / 2)
GROUP BY rooms, listings, avg_price_per_sqm
