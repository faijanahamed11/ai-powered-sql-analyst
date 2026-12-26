# from sqlalchemy import text
# from app.database import readonly_engine

# try:
#     with readonly_engine.connect() as connection:

#         with connection.begin():
#             connection.execute(text("SET TRANSACTION READ ONLY"))

#             checks = {
#                 "Database user": "SELECT current_user",

#                 "Can SELECT": """
#                     SELECT has_table_privilege(
#                         current_user,
#                         'public.order_items',
#                         'SELECT'
#                     )
#                 """,

#                 "RLS active": """
#                     SELECT row_security_active(
#                         'public.order_items'::regclass
#                     )
#                 """,

#                 "Order items count": """
#                     SELECT COUNT(*) FROM public.order_items
#                 """,

#                 "Products count": """
#                     SELECT COUNT(*) FROM public.products
#                 """
#             }

#             for label, query in checks.items():
#                 value = connection.execute(
#                     text(query)
#                 ).scalar()

#                 print(f"{label}: {value}")

# except Exception as error:
#     print("ERROR:", repr(error))



from sqlalchemy import text
from app.database import readonly_engine

sql = """
SELECT
    COALESCE(
        t.product_category_name_english,
        p.product_category_name
    ) AS product_category,
    COUNT(DISTINCT oi.order_id) AS total_orders
FROM public.order_items oi
JOIN public.products p
    ON oi.product_id = p.product_id
LEFT JOIN public.category_translation t
    ON p.product_category_name = t.product_category_name
GROUP BY 1
ORDER BY total_orders DESC
LIMIT 10;
"""

with readonly_engine.connect() as connection:
    with connection.begin():
        connection.execute(text("SET TRANSACTION READ ONLY"))

        result = connection.execute(text(sql))

        for row in result:
            print(dict(row._mapping))
