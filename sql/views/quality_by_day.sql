-- Parse success over time: of the posts first seen each day, how many became
-- apartments and how many of those had a price. A sudden drop means Facebook
-- or the posts changed and the scraper or parser needs a look.
SELECT
    DATE(r.first_seen_at) AS day,
    COUNT(*) AS posts,
    COUNT(a.post_id) AS apartments,
    ROUND(100.0 * COUNT(a.price) / NULLIF(COUNT(a.post_id), 0), 1) AS price_found_pct
FROM raw_posts r
LEFT JOIN apartments a ON a.post_id = r.post_id
GROUP BY DATE(r.first_seen_at)
