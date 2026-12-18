"""Unit tests for scripts/load_db.py using synthetic Olist CSV fixtures."""

from pathlib import Path

from sqlalchemy import create_engine, text

from scripts.load_db import load_database


def test_load_database_creates_schema_and_loads_csvs(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    (data_dir / "product_category_name_translation.csv").write_text(
        "\ufeffproduct_category_name,product_category_name_english\n"
        "beleza_saude,health_beauty\n",
        encoding="utf-8",
    )
    (data_dir / "olist_customers_dataset.csv").write_text(
        "customer_id,customer_unique_id,customer_zip_code_prefix,customer_city,customer_state\n"
        "c1,u1,01001,sao paulo,SP\n",
        encoding="utf-8",
    )
    (data_dir / "olist_sellers_dataset.csv").write_text(
        "seller_id,seller_zip_code_prefix,seller_city,seller_state\n"
        "s1,02002,campinas,SP\n",
        encoding="utf-8",
    )
    (data_dir / "olist_products_dataset.csv").write_text(
        "product_id,product_category_name,product_name_lenght,product_description_lenght,"
        "product_photos_qty,product_weight_g,product_length_cm,product_height_cm,product_width_cm\n"
        "p1,beleza_saude,20,100,2,500,10,10,10\n",
        encoding="utf-8",
    )
    (data_dir / "olist_orders_dataset.csv").write_text(
        "order_id,customer_id,order_status,order_purchase_timestamp,order_approved_at,"
        "order_delivered_carrier_date,order_delivered_customer_date,order_estimated_delivery_date\n"
        "o1,c1,delivered,2018-01-01 10:00:00,2018-01-01 10:15:00,"
        "2018-01-02 12:00:00,2018-01-05 14:00:00,2018-01-10 00:00:00\n",
        encoding="utf-8",
    )
    (data_dir / "olist_order_items_dataset.csv").write_text(
        "order_id,order_item_id,product_id,seller_id,shipping_limit_date,price,freight_value\n"
        "o1,1,p1,s1,2018-01-04 10:00:00,120.5,15.0\n",
        encoding="utf-8",
    )
    (data_dir / "olist_order_payments_dataset.csv").write_text(
        "order_id,payment_sequential,payment_type,payment_installments,payment_value\n"
        "o1,1,credit_card,3,135.5\n",
        encoding="utf-8",
    )
    (data_dir / "olist_order_reviews_dataset.csv").write_text(
        "review_id,order_id,review_score,review_comment_title,review_comment_message,"
        "review_creation_date,review_answer_timestamp\n"
        "r1,o1,5,Great,Fast delivery,2018-01-06 00:00:00,2018-01-06 12:00:00\n",
        encoding="utf-8",
    )

    db_path = tmp_path / "test_olist.db"
    db_url = f"sqlite:///{db_path.as_posix()}"

    counts = load_database(database_url=db_url, data_dir=data_dir)
    assert len(counts) == 8
    assert all(v == 1 for v in counts.values())

    engine = create_engine(db_url)
    with engine.connect() as conn:
        eng = conn.execute(
            text(
                "SELECT t.product_category_name_english "
                "FROM products p JOIN product_category_name_translation t "
                "ON p.product_category_name = t.product_category_name"
            )
        ).scalar_one()
        assert eng == "health_beauty"
