-- How often the parser found each field, in percent of all saved apartments.
-- A low number shows which part of the parser to improve next.
SELECT
    COUNT(*) AS apartments,
    ROUND(100.0 * COUNT(price) / COUNT(*), 1) AS price_pct,
    ROUND(100.0 * COUNT(rooms) / COUNT(*), 1) AS rooms_pct,
    ROUND(100.0 * COUNT(size_sqm) / COUNT(*), 1) AS size_pct,
    ROUND(100.0 * COUNT(floor) / COUNT(*), 1) AS floor_pct,
    ROUND(100.0 * COUNT(city) / COUNT(*), 1) AS city_pct,
    ROUND(100.0 * COUNT(neighborhood) / COUNT(*), 1) AS neighborhood_pct,
    ROUND(100.0 * COUNT(street) / COUNT(*), 1) AS street_pct,
    ROUND(100.0 * COUNT(phone) / COUNT(*), 1) AS phone_pct,
    ROUND(100.0 * COUNT(entry_date) / COUNT(*), 1) AS entry_date_pct
FROM apartments
