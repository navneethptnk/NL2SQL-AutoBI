"""Unit tests for Schema-Aware RAG retriever."""

from backend.schema_rag import SchemaRetriever


def test_gmv_question_retrieves_order_items_and_orders() -> None:
    retriever = SchemaRetriever()
    ctx = retriever.retrieve("What is the total GMV by product category in English?")
    assert "order_items" in ctx.table_names
    assert "products" in ctx.table_names
    assert "product_category_name_translation" in ctx.table_names
    assert any("GMV" in m for m in ctx.matched_metrics)


def test_join_closure_bridges_customers_and_order_items() -> None:
    retriever = SchemaRetriever()
    ctx = retriever.retrieve("Which customer states have the highest total item price and freight?")
    assert "customers" in ctx.table_names
    assert "order_items" in ctx.table_names
    assert "orders" in ctx.table_names


def test_delivery_delay_question_retrieves_orders_and_reviews() -> None:
    retriever = SchemaRetriever()
    ctx = retriever.retrieve("Compare average delivery delay in days by customer review score")
    assert "orders" in ctx.table_names
    assert "order_reviews" in ctx.table_names
    assert any("Delivery Delay" in m for m in ctx.matched_metrics)


def test_five_table_analytical_query_retains_all_entities() -> None:
    retriever = SchemaRetriever()
    ctx = retriever.retrieve(
        "Which top sellers in SP have the highest GMV and average review score among delivered orders from RJ customers?"
    )
    for expected in ("sellers", "order_items", "orders", "order_reviews", "customers"):
        assert expected in ctx.table_names
