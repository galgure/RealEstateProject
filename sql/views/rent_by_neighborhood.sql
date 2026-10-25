-- Typical rent in each neighborhood (median, see rent_by_rooms.sql for how).
-- Neighborhoods differ in how big their flats are, so the average number of rooms
-- and the price per square meter are shown too, to compare them fairly.
WITH ranked AS (
    SELECT
        city,
        neighborhood,
        price,
        ROW_NUMBER() OVER (PARTITION BY city, neighborhood ORDER BY price) AS position,
        COUNT(*) OVER (PARTITION BY city, neighborhood) AS listings,
        AVG(rooms) OVER (PARTITION BY city, neighborhood) AS avg_rooms,
        AVG(price_per_sqm) OVER (PARTITION BY city, neighborhood) AS avg_price_per_sqm
    FROM rent_base
    WHERE neighborhood IS NOT NULL
)
SELECT
    city,
    neighborhood,
    listings,
    ROUND(AVG(price)) AS median_price,
    ROUND(CAST(avg_rooms AS NUMERIC), 1) AS avg_rooms,
    ROUND(avg_price_per_sqm) AS avg_price_per_sqm
FROM ranked
WHERE listings >= 3
  AND position IN ((listings + 1) / 2, (listings + 2) / 2)
GROUP BY city, neighborhood, listings, avg_rooms, avg_price_per_sqm
