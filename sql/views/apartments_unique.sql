-- One row per apartment, even when the same flat was posted in several groups
-- or posted again a few days later (each repost gets a new post_id).
--
-- Two posts count as the same apartment when they have:
--   * the same phone, price and rooms (one landlord has one phone, but a broker
--     uses the same phone for many flats, so price and rooms are needed too), or
--   * no phone and exactly the same text.
-- Of each group, the first post seen is kept. Nothing is deleted: the raw rows
-- stay in the tables, so this rule can be changed later and the view rebuilt.
SELECT *
FROM (
    SELECT
        a.*,
        ROW_NUMBER() OVER (same_apartment ORDER BY r.first_seen_at, a.post_id) AS copy_number,
        -- Without ORDER BY these look at the whole group, not just the posts before this one.
        COUNT(*) OVER same_apartment AS times_posted,
        MIN(r.first_seen_at) OVER same_apartment AS first_posted_at,
        MAX(r.last_seen_at) OVER same_apartment AS last_posted_at
    FROM apartments a
    JOIN raw_posts r ON r.post_id = a.post_id
    WINDOW same_apartment AS (
        PARTITION BY
            a.phone, a.price, a.rooms,
            -- Without a phone, only identical text counts. An empty text (an
            -- image-only post) never matches another post.
            CASE WHEN a.phone IS NULL THEN COALESCE(NULLIF(r.text, ''), a.post_id) END
    )
) numbered
WHERE copy_number = 1
