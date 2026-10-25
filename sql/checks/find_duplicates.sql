-- Run this in the Neon SQL Editor to see which apartments were posted more than
-- once, and how many times. Same rule as the apartments_unique view.
SELECT phone, price, rooms, COUNT(*) AS times
FROM apartments
WHERE phone IS NOT NULL
GROUP BY phone, price, rooms
HAVING COUNT(*) > 1
ORDER BY times DESC;
