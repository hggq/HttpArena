--! item_by_id
SELECT id, name, category, price, quantity, active, tags, rating_score, rating_count FROM items WHERE id = :id;

--! update_item
UPDATE items SET name = :name, price = :price, quantity = :quantity WHERE id = :id;

--! user_by_id
SELECT id, name, email, plan FROM users WHERE id = :id;
