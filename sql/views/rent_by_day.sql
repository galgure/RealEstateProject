-- How many apartments were posted each day, and their typical rent (median, see
-- rent_by_rooms.sql for how). Uses the day each apartment was first posted, so a
-- repost doesn't count again. With a few months of data this shows whether rents
-- are going up.
WITH ranked AS (
    SELECT
        DATE(first_posted_at) AS day,
        price,
        ROW_NUMBER() OVER (PARTITION BY DATE(first_posted_at) ORDER BY price) AS position,
        COUNT(*) OVER (PARTITION BY DATE(first_posted_at)) AS listings
    FROM rent_base
)
SELECT day, listings, ROUND(AVG(price)) AS median_price
FROM ranked
WHERE position IN ((listings + 1) / 2, (listings + 2) / 2)
GROUP BY day, listings
