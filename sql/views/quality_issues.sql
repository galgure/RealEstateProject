-- Values that are probably wrong: one row per problem found.
-- They are flagged, not deleted, so they can be checked by hand against the post.
SELECT post_id, 'price out of range' AS issue, CAST(price AS TEXT) AS value
FROM apartments WHERE price < 1000 OR price > 50000
UNION ALL
SELECT post_id, 'rooms out of range', CAST(rooms AS TEXT)
FROM apartments WHERE rooms < 1 OR rooms > 10
UNION ALL
SELECT post_id, 'size out of range', CAST(size_sqm AS TEXT)
FROM apartments WHERE size_sqm < 10 OR size_sqm > 500
UNION ALL
SELECT post_id, 'floor out of range', CAST(floor AS TEXT)
FROM apartments WHERE floor < -2 OR floor > 60
UNION ALL
SELECT post_id, 'too small for the rooms', CAST(size_sqm AS TEXT) || ' sqm, ' || CAST(rooms AS TEXT) || ' rooms'
FROM apartments WHERE size_sqm IS NOT NULL AND rooms IS NOT NULL AND size_sqm < rooms * 8
