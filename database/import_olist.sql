-- Import customers
COPY customers
FROM '/tmp/olist/olist_customers_dataset.csv'
WITH (FORMAT CSV, HEADER TRUE);

-- Import sellers
COPY sellers
FROM '/tmp/olist/olist_sellers_dataset.csv'
WITH (FORMAT CSV, HEADER TRUE);

-- Import category translations
COPY category_translation
FROM '/tmp/olist/product_category_name_translation.csv'
WITH (FORMAT CSV, HEADER TRUE);

-- Import products
COPY products
FROM '/tmp/olist/olist_products_dataset.csv'
WITH (FORMAT CSV, HEADER TRUE);

-- Import geolocation
COPY geolocation (
    geolocation_zip_code_prefix,
    geolocation_lat,
    geolocation_lng,
    geolocation_city,
    geolocation_state
)
FROM '/tmp/olist/olist_geolocation_dataset.csv'
WITH (FORMAT CSV, HEADER TRUE);

-- Import orders
COPY orders
FROM '/tmp/olist/olist_orders_dataset.csv'
WITH (FORMAT CSV, HEADER TRUE);

-- Import order items
COPY order_items
FROM '/tmp/olist/olist_order_items_dataset.csv'
WITH (FORMAT CSV, HEADER TRUE);

-- Import payments
COPY order_payments
FROM '/tmp/olist/olist_order_payments_dataset.csv'
WITH (FORMAT CSV, HEADER TRUE);

-- Import reviews
COPY order_reviews
FROM '/tmp/olist/olist_order_reviews_dataset.csv'
WITH (FORMAT CSV, HEADER TRUE);
