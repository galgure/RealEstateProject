-- Do apartments offered through a broker (תיווך) ask for more rent?
-- Split by number of rooms, so 4-room broker flats are compared with 4-room
-- flats without a broker, not with studios. Median as in rent_by_rooms.sql.
WITH labeled AS (
    SELECT
        rooms,
        price,
        CASE WHEN broker THEN 'broker' WHEN NOT broker THEN 'no broker' ELSE 'not said' END AS broker
    FROM rent_base
    WHERE rooms IS NOT NULL
),
ranked AS (
    SELECT
        rooms,
        broker,
        price,
        ROW_NUMBER() OVER (PARTITION BY rooms, broker ORDER BY price) AS position,
        COUNT(*) OVER (PARTITION BY rooms, broker) AS listings
    FROM labeled
)
SELECT rooms, broker, listings, ROUND(AVG(price)) AS median_price
FROM ranked
WHERE listings >= 3
  AND position IN ((listings + 1) / 2, (listings + 2) / 2)
GROUP BY rooms, broker, listings
