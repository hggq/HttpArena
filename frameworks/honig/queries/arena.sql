--! items_by_price
SELECT id, name, category, price, quantity, active, tags, rating_score, rating_count
FROM items
WHERE price BETWEEN :min_price AND :max_price
LIMIT :row_limit;

--! fortunes
SELECT id, message FROM fortune;
