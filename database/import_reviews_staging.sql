COPY order_reviews_staging
FROM '/tmp/olist/olist_order_reviews_dataset.csv'
WITH (FORMAT CSV, HEADER TRUE);
