-- The apartments the rent statistics are built on:
--   * each apartment once (apartments_unique), so a flat posted in 5 groups counts once
--   * whole apartments only: a room in a shared flat or a sublet costs much less
--     than an apartment with the same number of rooms
--   * with a price, and without the values quality_issues flags as probably wrong
SELECT
    u.*,
    CASE WHEN u.size_sqm > 0 THEN 1.0 * u.price / u.size_sqm END AS price_per_sqm
FROM apartments_unique u
WHERE u.price IS NOT NULL
  AND COALESCE(u.listing_type, 'apartment') = 'apartment'
  AND u.post_id NOT IN (SELECT post_id FROM quality_issues)
