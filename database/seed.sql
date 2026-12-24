BEGIN;

-- 1. Insert 10 product categories
INSERT INTO categories (category_name, description)
SELECT category_name, description
FROM (
    VALUES
    ('Electronics', 'Electronic devices and accessories'),
    ('Clothing', 'Apparel and fashion'),
    ('Home & Kitchen', 'Household and kitchen products'),
    ('Books', 'Books and educational material'),
    ('Sports', 'Sports and fitness equipment'),
    ('Beauty', 'Beauty and personal care'),
    ('Toys', 'Toys and games'),
    ('Furniture', 'Home and office furniture'),
    ('Grocery', 'Daily grocery products'),
    ('Accessories', 'Everyday accessories')
) AS data(category_name, description);


-- 2. Insert 1,000 customers
INSERT INTO customers (
    first_name,
    last_name,
    email,
    city,
    state,
    registration_date
)
SELECT
    (ARRAY[
        'Aarav', 'Vivaan', 'Aditya', 'Arjun', 'Rahul',
        'Priya', 'Ananya', 'Ishita', 'Neha', 'Sneha',
        'Rohan', 'Karan', 'Aisha', 'Meera', 'Kabir'
    ])[((g - 1) % 15) + 1],

    (ARRAY[
        'Sharma', 'Verma', 'Singh', 'Kumar', 'Gupta',
        'Patel', 'Agarwal', 'Khan', 'Das', 'Mishra'
    ])[((g - 1) % 10) + 1],

    'customer' || g || '@example.com',

    (ARRAY[
        'Lucknow', 'Delhi', 'Mumbai', 'Bengaluru',
        'Noida', 'Pune', 'Hyderabad', 'Jaipur',
        'Kolkata', 'Chennai'
    ])[((g - 1) % 10) + 1],

    (ARRAY[
        'Uttar Pradesh', 'Delhi', 'Maharashtra',
        'Karnataka', 'Telangana', 'Rajasthan',
        'West Bengal', 'Tamil Nadu'
    ])[((g - 1) % 8) + 1],

    CURRENT_DATE - ((g * 7) % 1000)
FROM generate_series(1, 1000) AS g;


-- 3. Insert 200 products
INSERT INTO products (
    category_id,
    product_name,
    price,
    stock_quantity
)
SELECT
    ((g - 1) % 10) + 1,
    'Product ' || g,
    (100 + ((g * 137) % 4900))::NUMERIC(12,2),
    10 + ((g * 13) % 200)
FROM generate_series(1, 200) AS g;


-- 4. Insert 5,000 orders
INSERT INTO orders (
    customer_id,
    order_date,
    order_status,
    total_amount
)
SELECT
    ((g * 37 - 1) % 1000) + 1,
    CURRENT_DATE - ((g * 11) % 540),

    CASE
        WHEN g % 10 = 0 THEN 'cancelled'
        WHEN g % 10 = 1 THEN 'returned'
        WHEN g % 10 IN (2, 3) THEN 'processing'
        WHEN g % 10 IN (4, 5) THEN 'shipped'
        ELSE 'delivered'
    END,

    0
FROM generate_series(1, 5000) AS g;


-- 5. Insert 15,000 order items
-- Each order receives exactly 3 items
INSERT INTO order_items (
    order_id,
    product_id,
    quantity,
    unit_price,
    discount
)
SELECT
    ((g - 1) % 5000) + 1,
    ((g * 17 - 1) % 200) + 1,
    ((g - 1) % 5) + 1,
    p.price,

    LEAST(
        p.price * (((g - 1) % 5) + 1) * 0.10,
        (g % 4) * 5.00
    )::NUMERIC(12,2)

FROM generate_series(1, 15000) AS g
JOIN products p
    ON p.product_id = ((g * 17 - 1) % 200) + 1;


-- 6. Calculate actual order totals from order items
UPDATE orders o
SET total_amount = item_totals.total
FROM (
    SELECT
        order_id,
        SUM(quantity * unit_price - discount) AS total
    FROM order_items
    GROUP BY order_id
) AS item_totals
WHERE o.order_id = item_totals.order_id;

COMMIT;
